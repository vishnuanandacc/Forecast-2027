"""Wholesale store: orders dated on ship date, Faire flag and retailer history."""
import pandas as pd

from src.loading import contains_any, local_date, parse_timestamps
from src.orders import add_order_history, aggregate_to_orders, parse_money_columns
from src.weeks import week_start

WHOLESALE_SUM_COLUMNS = ["gross_sales", "discounts", "net_sales", "units"]


def prepare_wholesale_orders(raw_orders, config):
    """Turn raw wholesale rows into one row per order with numbers, order time and fulfillment time."""
    order_lines = parse_money_columns(raw_orders, WHOLESALE_SUM_COLUMNS)
    orders = aggregate_to_orders(order_lines, WHOLESALE_SUM_COLUMNS)
    orders = orders.rename(columns={"net_sales": "net_sales_order_basis"})
    # There is no wholesale refunds extract, so returns are whatever separates gross - discounts from net,
    # netted on the order itself.
    orders["refunds"] = orders["gross_sales"] - orders["discounts"] - orders["net_sales_order_basis"]
    for column in ["created_at", "fulfilled_at"]:
        orders[column] = parse_timestamps(orders[column], config["store_timezone"], config["naive_timestamp_timezone"])
    orders["order_date"] = local_date(orders["created_at"])
    orders["forecast_channel"] = config["channels"]["wholesale_channel"]
    return orders


def add_ship_week(orders, end_date):
    """Date each order on its ship date. Orders not shipped by the end date are kept but flagged, with no week."""
    ship_date = local_date(orders["fulfilled_at"])
    is_fulfilled = ship_date.notna() & (ship_date <= end_date)
    shipped = orders.assign(is_fulfilled=is_fulfilled, ship_date=ship_date.where(is_fulfilled))
    shipped["week_start"] = week_start(shipped["ship_date"])
    return shipped


def flag_faire(orders, faire_rule):
    """Set is_faire from the rule in config: the chosen column contains one of the listed texts."""
    is_faire = contains_any(orders[faire_rule["field"]], faire_rule["contains"])
    return orders.assign(is_faire=is_faire)


def add_retailer_history(orders, bucket_settings):
    """Add first order date, new-retailer flag and age bucket, from each retailer's full order history."""
    return add_order_history(
        orders,
        key_column="retailer_key",
        new_flag_column="is_new_retailer",
        bucket_column="retailer_age_bucket",
        bucket_settings=bucket_settings,
    )


def unfulfilled_summary(orders):
    """Count wholesale orders not shipped by the end date, with their net sales, by order year."""
    unfulfilled = orders.loc[~orders["is_fulfilled"]]
    summary = unfulfilled.groupby(unfulfilled["order_date"].dt.year.rename("order_year")).agg(
        orders=("order_id", "size"), net_sales_order_basis=("net_sales_order_basis", "sum")
    )
    return summary.reset_index()


def non_faire_by_year(orders):
    """Wholesale orders not identified as Faire: count, net sales and share of wholesale net sales, by order year."""
    order_year = orders["order_date"].dt.year.rename("order_year")
    totals = orders.groupby(order_year)["net_sales_order_basis"].sum().rename("wholesale_net_sales")
    non_faire = orders.loc[~orders["is_faire"]]
    non_faire_totals = non_faire.groupby(order_year[~orders["is_faire"]]).agg(
        non_faire_orders=("order_id", "size"), non_faire_net_sales=("net_sales_order_basis", "sum")
    )
    summary = pd.concat([totals, non_faire_totals], axis=1).fillna(0)
    summary["non_faire_orders"] = summary["non_faire_orders"].astype("int64")
    summary["non_faire_share"] = summary["non_faire_net_sales"] / summary["wholesale_net_sales"].where(
        summary["wholesale_net_sales"] != 0
    )
    return summary.reset_index()
