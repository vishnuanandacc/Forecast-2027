"""weekly_channel: one row per week x forecast channel for the retail and wholesale stores."""
import pandas as pd

from src.checkpoints import checked_merge
from src.loading import parse_dates, parse_number
from src.weeks import add_week_columns, all_weeks, week_start, week_start_of

RETAIL_ORDER_SUMS = [
    "gross_sales", "discounts", "net_sales_order_basis", "sales_before_returns", "orders", "units",
    "new_customers", "returning_customers", "new_sales", "returning_sales",
    "returning_orders_year_1", "returning_orders_year_2", "returning_orders_year_3_plus",
]
RETAIL_REFUND_SUMS = ["refunds", "new_refunds", "returning_refunds"]
CUSTOMER_COLUMNS = [
    "new_customers", "returning_customers", "new_customer_net_sales", "returning_net_sales",
    "returning_orders_year_1", "returning_orders_year_2", "returning_orders_year_3_plus",
]


def series_week_range(orders_retail, refunds_retail, orders_wholesale, end_date):
    """Return the first and last week_start of the weekly series: first activity to the end date's week."""
    first_week = min(
        orders_retail["week_start"].min(), refunds_retail["week_start"].min(), orders_wholesale["week_start"].min()
    )
    return first_week, week_start_of(end_date)


def week_channel_grid(first_week, last_week, channels):
    """Return every week x channel pair, so each channel has a continuous weekly series."""
    grid = pd.MultiIndex.from_product([all_weeks(first_week, last_week), channels], names=["week_start", "forecast_channel"])
    return grid.to_frame(index=False)


def retail_order_week_totals(orders):
    """Sum retail orders to week x channel (order week), with new and returning customer splits."""
    is_new = orders["is_new_customer"].eq(True).fillna(False).astype(bool)
    is_returning = orders["is_new_customer"].eq(False).fillna(False).astype(bool)
    bucket = orders["customer_age_bucket"]
    # Sales before returns go in the order's week; returns go in the refund's week (Shopify's basis).
    sales_before_returns = orders["net_sales_order_basis"] + orders["refunds"]
    work = orders.assign(
        sales_before_returns=sales_before_returns,
        new_order=is_new.astype("int64"),
        new_sales=sales_before_returns.where(is_new, 0.0),
        returning_sales=sales_before_returns.where(is_returning, 0.0),
        returning_key=orders["customer_key"].where(is_returning),
        returning_orders_year_1=(is_returning & bucket.eq("year_1").fillna(False)).astype("int64"),
        returning_orders_year_2=(is_returning & bucket.eq("year_2").fillna(False)).astype("int64"),
        returning_orders_year_3_plus=(is_returning & bucket.eq("year_3_plus").fillna(False)).astype("int64"),
    )
    return work.groupby(["week_start", "forecast_channel"]).agg(
        gross_sales=("gross_sales", "sum"),
        discounts=("discounts", "sum"),
        net_sales_order_basis=("net_sales_order_basis", "sum"),
        sales_before_returns=("sales_before_returns", "sum"),
        orders=("order_id", "size"),
        units=("units", "sum"),
        new_customers=("new_order", "sum"),
        returning_customers=("returning_key", "nunique"),
        new_sales=("new_sales", "sum"),
        returning_sales=("returning_sales", "sum"),
        returning_orders_year_1=("returning_orders_year_1", "sum"),
        returning_orders_year_2=("returning_orders_year_2", "sum"),
        returning_orders_year_3_plus=("returning_orders_year_3_plus", "sum"),
    ).reset_index()


def retail_refund_week_totals(refunds):
    """Sum retail refunds to week x channel on the week they were processed, split by new and returning."""
    is_new = refunds["is_new_customer"].eq(True).fillna(False).astype(bool)
    is_returning = refunds["is_new_customer"].eq(False).fillna(False).astype(bool)
    work = refunds.assign(
        new_refunds=refunds["refund_amount"].where(is_new, 0.0),
        returning_refunds=refunds["refund_amount"].where(is_returning, 0.0),
    )
    return work.groupby(["week_start", "forecast_channel"]).agg(
        refunds=("refund_amount", "sum"),
        new_refunds=("new_refunds", "sum"),
        returning_refunds=("returning_refunds", "sum"),
    ).reset_index()


def build_retail_weekly(orders, refunds, first_week, last_week, channels, amazon_channel):
    """Retail weekly figures per channel on Shopify's basis, with zeros for weeks with no activity."""
    grid = week_channel_grid(first_week, last_week, channels)
    keys = ["week_start", "forecast_channel"]
    weekly = checked_merge(grid, retail_order_week_totals(orders), "retail grid x order totals", on=keys, how="left")
    weekly = checked_merge(weekly, retail_refund_week_totals(refunds), "retail grid x refund totals", on=keys, how="left")
    weekly[RETAIL_ORDER_SUMS + RETAIL_REFUND_SUMS] = weekly[RETAIL_ORDER_SUMS + RETAIL_REFUND_SUMS].fillna(0)
    weekly["net_sales"] = weekly["sales_before_returns"] - weekly["refunds"]
    weekly["new_customer_net_sales"] = weekly["new_sales"] - weekly["new_refunds"]
    weekly["returning_net_sales"] = weekly["returning_sales"] - weekly["returning_refunds"]
    # Amazon orders are never part of customer metrics (Amazon masks buyer emails).
    weekly.loc[weekly["forecast_channel"] == amazon_channel, CUSTOMER_COLUMNS] = float("nan")
    weekly["store"] = "retail"
    return weekly


def build_wholesale_weekly(orders, first_week, last_week, wholesale_channel):
    """Wholesale weekly figures on ship week, with retailer counts and non-Faire net sales."""
    shipped = orders.loc[orders["is_fulfilled"]]
    is_new = shipped["is_new_retailer"].eq(True).fillna(False).astype(bool)
    work = shipped.assign(
        new_order=is_new.astype("int64"),
        reorder_key=shipped["retailer_key"].where(~is_new),
        non_faire_net_sales=shipped["net_sales_order_basis"].where(~shipped["is_faire"], 0.0),
    )
    totals = work.groupby(["week_start", "forecast_channel"]).agg(
        gross_sales=("gross_sales", "sum"),
        discounts=("discounts", "sum"),
        net_sales_order_basis=("net_sales_order_basis", "sum"),
        refunds=("refunds", "sum"),
        orders=("order_id", "size"),
        units=("units", "sum"),
        active_retailers=("retailer_key", "nunique"),
        new_retailers=("new_order", "sum"),
        reorder_retailers=("reorder_key", "nunique"),
        non_faire_net_sales=("non_faire_net_sales", "sum"),
    ).reset_index()
    grid = week_channel_grid(first_week, last_week, [wholesale_channel])
    weekly = checked_merge(grid, totals, "wholesale grid x order totals", on=["week_start", "forecast_channel"], how="left")
    weekly[list(totals.columns[2:])] = weekly[list(totals.columns[2:])].fillna(0)
    # No wholesale refunds extract exists, so wholesale net sales stay on the order (order basis).
    weekly["net_sales"] = weekly["net_sales_order_basis"]
    weekly["store"] = "wholesale"
    return weekly


def align_asp_to_weeks(raw_asp, store_timezone):
    """Put the ASP export on Sun-Sat weeks: each row goes to the week containing its date.

    Two rows landing in the same week are left as they are, so check 3 (unique keys) flags them.
    """
    asp = pd.DataFrame({
        "week_start": week_start(parse_dates(raw_asp["date"], store_timezone)),
        "asp": parse_number(raw_asp["asp"], "asp", blank_as_zero=False),
    })
    return add_week_columns(asp.sort_values("week_start").reset_index(drop=True))


def combine_weekly_channel(retail_weekly, wholesale_weekly):
    """Stack retail and wholesale weekly rows and add AOV, units per order and the week helper columns."""
    weekly = pd.concat([retail_weekly, wholesale_weekly], ignore_index=True)
    has_orders = weekly["orders"].where(weekly["orders"] != 0)
    weekly["aov"] = weekly["net_sales"] / has_orders
    weekly["units_per_order"] = weekly["units"] / has_orders
    weekly = add_week_columns(weekly)
    return weekly.sort_values(["week_start", "store", "forecast_channel"]).reset_index(drop=True)
