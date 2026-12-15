"""Checkpoint 4 (CLAUDE.md): checks run at the end, before saving. Any failure stops the build.

Each check returns a dict: number, name, passed, summary (one line with the numbers), tables (title, table).
"""
import pandas as pd

from src.checkpoints import checked_merge
from src.loading import normalize_label, parse_number
from src.privacy import find_personal_data
from src.retail import unmapped_channel_summary
from src.schema import SCHEMA
from src.wholesale import non_faire_by_year


def check_result(number, name, passed, summary, tables=None):
    """Package the outcome of one check."""
    return {"number": number, "name": name, "passed": bool(passed), "summary": summary, "tables": tables or []}


# --- Net sales helpers -------------------------------------------------------------------------

def retail_shopify_basis(orders, refunds, group_column):
    """Retail net sales on Shopify's basis by calendar year x group_column.

    Sales before returns count in the order's year; refunds count in the year they were processed.
    """
    sales = pd.DataFrame({
        "year": orders["order_date"].dt.year,
        group_column: orders[group_column],
        "net_sales": orders["net_sales_order_basis"] + orders["refunds"],
    })
    returns = pd.DataFrame({
        "year": refunds["refund_date"].dt.year,
        group_column: refunds[group_column],
        "net_sales": -refunds["refund_amount"],
    })
    both = pd.concat([sales, returns], ignore_index=True)
    return both.groupby(["year", group_column], dropna=False)["net_sales"].sum().reset_index()


def wholesale_by_order_year(orders):
    """Wholesale net sales by order year x sales channel, the way Shopify's reports date them."""
    by_year = pd.DataFrame({
        "year": orders["order_date"].dt.year,
        "sales_channel": orders["sales_channel"],
        "net_sales": orders["net_sales_order_basis"],
    })
    return by_year.groupby(["year", "sales_channel"], dropna=False)["net_sales"].sum().reset_index()


def net_sales_by_year_and_channel(orders_retail, refunds_retail, orders_wholesale):
    """Final net sales by year x forecast channel: retail on Shopify's basis by date, wholesale by ship year."""
    retail = retail_shopify_basis(orders_retail, refunds_retail, "forecast_channel")
    shipped = orders_wholesale.loc[orders_wholesale["is_fulfilled"]]
    wholesale = pd.DataFrame({
        "year": shipped["ship_date"].dt.year,
        "forecast_channel": shipped["forecast_channel"],
        "net_sales": shipped["net_sales_order_basis"],
    })
    both = pd.concat([retail, wholesale], ignore_index=True)
    return both.pivot_table(index="year", columns="forecast_channel", values="net_sales", aggfunc="sum", fill_value=0.0)


# --- Check 1: Shopify match --------------------------------------------------------------------

def our_shopify_totals(retail, wholesale, reasons_in_reports):
    """Our net sales by year x store x sales channel, split into kept data and exclusions Shopify still reports."""
    retail_added_back = retail["excluded_orders"].loc[retail["excluded_orders"]["exclusion_reason"].isin(reasons_in_reports)]
    refund_reasons = [f"order excluded: {reason}" for reason in reasons_in_reports]
    refunds_added_back = retail["excluded_refunds"].loc[retail["excluded_refunds"]["exclusion_reason"].isin(refund_reasons)]
    refunds_added_back = checked_merge(
        refunds_added_back,
        retail["excluded_orders"][["order_id", "sales_channel"]],
        "excluded refunds x excluded orders",
        on="order_id",
        how="left",
    )
    wholesale_added_back = wholesale["excluded_orders"].loc[wholesale["excluded_orders"]["exclusion_reason"].isin(reasons_in_reports)]
    parts = [
        retail_shopify_basis(retail["orders"], retail["refunds"], "sales_channel").assign(store="retail", part="kept"),
        retail_shopify_basis(retail_added_back, refunds_added_back, "sales_channel").assign(store="retail", part="added_back"),
        wholesale_by_order_year(wholesale["orders"]).assign(store="wholesale", part="kept"),
        wholesale_by_order_year(wholesale_added_back).assign(store="wholesale", part="added_back"),
    ]
    stacked = pd.concat(parts, ignore_index=True)
    stacked["year"] = stacked["year"].astype("Int64")
    stacked["channel_key"] = normalize_label(stacked["sales_channel"]).fillna("(blank)")
    totals = stacked.pivot_table(index=["year", "store", "channel_key"], columns="part", values="net_sales", aggfunc="sum")
    totals = totals.reindex(columns=["kept", "added_back"]).fillna(0.0)
    return totals.reset_index()


def shopify_reported_by_year(reported_totals, store_names):
    """Shopify's own net sales by year x store x sales channel, with store names mapped to retail/wholesale."""
    store_by_name = {name.strip().lower(): store for store, name in store_names.items()}
    reported = pd.DataFrame({
        "year": parse_number(reported_totals["year"], "year").astype("Int64"),
        "store": normalize_label(reported_totals["store"]).map(store_by_name),
        "channel_key": normalize_label(reported_totals["sales_channel"]).fillna("(blank)"),
        "shopify_net_sales": parse_number(reported_totals["net_sales"], "net_sales"),
    })
    # A store name not in config stays visible as its own row, so the check fails on it.
    reported["store"] = reported["store"].fillna("unknown store: " + reported_totals["store"].astype(str))
    return reported.groupby(["year", "store", "channel_key"])["shopify_net_sales"].sum().reset_index()


def check_shopify_match(retail, wholesale, reported_totals, validation_settings):
    """Check 1: yearly net sales by store x sales channel match Shopify's own reports within tolerance."""
    reported = shopify_reported_by_year(reported_totals, validation_settings["shopify_store_names"])
    ours = our_shopify_totals(retail, wholesale, validation_settings["shopify_reasons_in_reports"])
    ours = ours.loc[ours["year"].isin(reported["year"])]  # compare only the years Shopify's file covers
    compared = reported.merge(ours, on=["year", "store", "channel_key"], how="outer")
    compared = compared.fillna({"shopify_net_sales": 0.0, "kept": 0.0, "added_back": 0.0})
    compared["our_total"] = compared["kept"] + compared["added_back"]
    compared["gap"] = compared["our_total"] - compared["shopify_net_sales"]
    tolerance = validation_settings["shopify_tolerance"]
    # Allowed gap: the larger of a dollar amount and a share of Shopify's figure.
    compared["allowed_gap"] = (compared["shopify_net_sales"].abs() * tolerance["pct"]).clip(lower=tolerance["abs_dollars"])
    compared["passed"] = compared["gap"].abs() <= compared["allowed_gap"]
    compared = compared.sort_values(["year", "store", "channel_key"]).reset_index(drop=True)
    failed = compared.loc[~compared["passed"]]
    summary = f"{len(compared)} year x store x channel rows compared; {len(failed)} outside tolerance."
    if len(failed) > 0:
        worst = failed.loc[failed["gap"].abs().idxmax()]
        summary += (
            f" Largest gap: {worst['year']} {worst['store']} '{worst['channel_key']}': ours {worst['our_total']:,.2f}"
            f" vs Shopify {worst['shopify_net_sales']:,.2f} (gap {worst['gap']:,.2f})."
        )
    tables = [("Net sales by year x store x sales channel (kept + added-back exclusions vs Shopify)", compared)]
    return check_result("1", "Shopify match", failed.empty, summary, tables)


# --- Check 2: NetSuite match -------------------------------------------------------------------

def check_netsuite_match(orders_retail, refunds_retail, orders_wholesale, netsuite_totals, validation_settings):
    """Check 2: company net sales by year within tolerance of NetSuite revenue; the gap is reported every year."""
    netsuite_year = pd.to_datetime(netsuite_totals["period"].astype(str).str.strip()).dt.year
    netsuite_revenue = parse_number(netsuite_totals["revenue"], "revenue")
    netsuite = netsuite_revenue.groupby(netsuite_year).sum().rename("netsuite_revenue").rename_axis("year")
    ours = net_sales_by_year_and_channel(orders_retail, refunds_retail, orders_wholesale).sum(axis=1)
    ours = ours.reindex(netsuite.index, fill_value=0.0).rename("our_net_sales")
    compared = pd.concat([netsuite, ours], axis=1).reset_index()
    compared["gap"] = compared["our_net_sales"] - compared["netsuite_revenue"]
    compared["gap_pct"] = compared["gap"] / compared["netsuite_revenue"].where(compared["netsuite_revenue"] != 0)
    allowed = validation_settings["netsuite_tolerance"]["pct"]
    compared["passed"] = compared["gap_pct"].abs() <= allowed
    gaps_by_year = "; ".join(f"{row.year}: {row.gap_pct:+.2%}" for row in compared.itertuples())
    summary = f"Gap by year (ours vs NetSuite, allowed ±{allowed:.0%}): {gaps_by_year}."
    passed = bool(compared["passed"].all())
    return check_result("2", "NetSuite match", passed, summary, [("Company net sales by year vs NetSuite", compared)])


# --- Checks 3 to 5: uniqueness, completeness, privacy ------------------------------------------

def check_uniqueness(datasets):
    """Check 3: order ids unique in the order tables; keys unique in every weekly table."""
    rows = []
    for name, frame in datasets.items():  # a loop over datasets, not rows
        key = SCHEMA[name]["key"]
        if key is None:
            continue
        duplicate_rows = int(frame.duplicated(subset=key).sum())
        rows.append({"dataset": name, "key": ", ".join(key), "duplicate_rows": duplicate_rows})
    table = pd.DataFrame(rows)
    failed = table.loc[table["duplicate_rows"] > 0]
    if failed.empty:
        summary = "All keys unique."
    else:
        summary = "Duplicate keys in: " + ", ".join(f"{row.dataset} ({row.duplicate_rows})" for row in failed.itertuples())
    return check_result("3", "Uniqueness", failed.empty, summary, [("Duplicate keys per dataset", table)])


def empty_value_counts(frame, dataset_name, columns):
    """Count empty values in the given columns of one dataset."""
    return [{"dataset": dataset_name, "column": column, "empty_values": int(frame[column].isna().sum())} for column in columns]


def week_coverage(frame, dataset_name):
    """Count missing weeks in a weekly dataset, per series (channel, source or group) where it has one."""
    series_column = SCHEMA[dataset_name]["series"]
    series_list = frame.groupby(series_column) if series_column else [("all", frame)]
    rows = []
    for series_name, series in series_list:  # a loop over a few series, not rows
        weeks = series["week_start"].dropna().drop_duplicates()
        expected_weeks = 0 if weeks.empty else int((weeks.max() - weeks.min()).days / 7) + 1
        rows.append({"dataset": dataset_name, "series": series_name, "weeks": len(weeks), "missing_weeks": expected_weeks - len(weeks)})
    return rows


def check_completeness(datasets):
    """Check 4: every order and refund has a channel, a week and a local date; no gaps in weekly series."""
    wholesale = datasets["orders_wholesale"]
    shipped = wholesale.loc[wholesale["is_fulfilled"].fillna(False)]
    empty_rows = (
        empty_value_counts(datasets["orders_retail"], "orders_retail", ["order_id", "forecast_channel", "created_at", "order_date", "week_start"])
        + empty_value_counts(datasets["refunds_retail"], "refunds_retail", ["order_id", "forecast_channel", "refund_date", "week_start"])
        + empty_value_counts(wholesale, "orders_wholesale", ["order_id", "forecast_channel", "order_date"])
        + empty_value_counts(shipped, "orders_wholesale (shipped)", ["ship_date", "week_start"])
    )
    empty_counts = pd.DataFrame(empty_rows)
    weekly_names = [name for name in datasets if SCHEMA[name]["key"] and "week_start" in SCHEMA[name]["key"]]
    coverage_rows = []
    for name in weekly_names:
        coverage_rows += week_coverage(datasets[name], name)
    coverage = pd.DataFrame(coverage_rows)
    empty_total = int(empty_counts["empty_values"].sum())
    missing_weeks = int(coverage["missing_weeks"].sum())
    summary = f"{empty_total} empty channel/date/week values; {missing_weeks} missing weeks across weekly series."
    tables = [("Empty values in required columns", empty_counts), ("Weekly series coverage", coverage)]
    return check_result("4", "Completeness", empty_total == 0 and missing_weeks == 0, summary, tables)


def check_privacy(datasets, privacy_settings):
    """Check 5: no output column is named like personal data or holds an '@' or a phone number."""
    problems = []
    for name, frame in datasets.items():  # a loop over datasets, not rows
        problems += find_personal_data(frame, name, privacy_settings)
    summary = "No personal data found." if not problems else f"{len(problems)} problems: " + "; ".join(problems)
    return check_result("5", "Privacy", not problems, summary)


# --- Checks 6 to 8: Amazon, customers, campaigns -----------------------------------------------

def check_amazon(orders_retail, amazon_settings):
    """Check 6: share of Online Store orders tagged Amazon by month; no Amazon orders after the stop date."""
    amazon_channel_key = amazon_settings["shopify_sales_channel"].strip().lower()
    is_online_store = (normalize_label(orders_retail["sales_channel"]) == amazon_channel_key).fillna(False).astype(bool)
    online_store = orders_retail.loc[is_online_store]
    month = online_store["order_date"].dt.to_period("M").astype(str).rename("month")
    by_month = online_store.groupby(month).agg(online_store_orders=("order_id", "size"), amazon_orders=("is_amazon", "sum"))
    by_month["amazon_share"] = by_month["amazon_orders"] / by_month["online_store_orders"]
    amazon = orders_retail.loc[orders_retail["is_amazon"]]
    stop_date = pd.Timestamp(amazon_settings["stop_date"])
    after_stop = amazon.loc[amazon["order_date"] > stop_date]
    on_other_channels = int((~is_online_store[orders_retail["is_amazon"]]).sum())
    last_date = amazon["order_date"].max()
    last_date_text = str(last_date.date()) if pd.notna(last_date) else "n/a"
    summary = (
        f"{len(amazon)} Amazon orders; last on {last_date_text}; {len(after_stop)} after the stop date {stop_date.date()}; "
        f"{on_other_channels} on a channel other than {amazon_settings['shopify_sales_channel']}."
    )
    tables = [("Online Store orders tagged Amazon, by month", by_month.reset_index())]
    return check_result("6", "Amazon", after_stop.empty, summary, tables)


def new_customers_by_year(orders_with_key):
    """Per year: orders flagged as a first order, and customers whose first order falls in that year."""
    order_year = orders_with_key["order_date"].dt.year.rename("year")
    flagged = orders_with_key.groupby(order_year)["is_new_customer"].sum().rename("is_new_customer_orders")
    customers = orders_with_key.drop_duplicates("customer_key")
    first_order_year = customers["first_order_date"].dt.year.rename("year")
    first_orders = customers.groupby(first_order_year).size().rename("customers_first_ordering")
    by_year = pd.concat([flagged, first_orders], axis=1).fillna(0).astype("int64")
    return by_year.reset_index()


def check_customer_logic(orders_retail):
    """Check 7: one first order per customer; new-customer counts match first orders per year; no Amazon in customer metrics."""
    with_key = orders_retail.loc[orders_retail["customer_key"].notna()]
    first_orders_per_customer = with_key.groupby("customer_key")["is_new_customer"].sum()
    customers_without_one_first = int((first_orders_per_customer != 1).sum())
    by_year = new_customers_by_year(with_key)
    years_not_matching = int((by_year["is_new_customer_orders"] != by_year["customers_first_ordering"]).sum())
    amazon = orders_retail.loc[orders_retail["is_amazon"]]
    amazon_in_customer_logic = int((amazon["customer_key"].notna() | amazon["is_new_customer"].notna()).sum())
    no_key = orders_retail.loc[orders_retail["customer_key"].isna() & ~orders_retail["is_amazon"]]
    passed = customers_without_one_first == 0 and years_not_matching == 0 and amazon_in_customer_logic == 0
    summary = (
        f"{len(first_orders_per_customer)} customers; {customers_without_one_first} without exactly one first order; "
        f"{years_not_matching} years where new-customer orders differ from first orders; "
        f"{amazon_in_customer_logic} Amazon orders in customer logic. "
        f"Note: {len(no_key)} non-Amazon orders (net sales {no_key['net_sales_order_basis'].sum():,.2f}) "
        f"have no email and so no customer."
    )
    return check_result("7", "Customer logic", passed, summary, [("New-customer orders vs first orders, by year", by_year)])


def check_campaigns(campaigns, campaign_settings, max_rows):
    """Check 8: every campaign has a valid group and a start date, and its end date isn't before its start."""
    bad_group = campaigns["group"].isna()
    if campaign_settings["valid_groups"]:
        bad_group = bad_group | ~campaigns["group"].isin(campaign_settings["valid_groups"])
    no_start_date = campaigns["start_date"].isna()
    end_before_start = campaigns["end_date"] < campaigns["start_date"]
    has_problem = bad_group | no_start_date | end_before_start
    problems = campaigns.assign(bad_group=bad_group, no_start_date=no_start_date, end_before_start=end_before_start)
    problems = problems.loc[has_problem, ["campaign", "group", "start_date", "end_date", "bad_group", "no_start_date", "end_before_start"]]
    summary = (
        f"{len(campaigns)} campaigns; {int(bad_group.sum())} with an invalid group, {int(no_start_date.sum())} "
        f"without a start date, {int(end_before_start.sum())} ending before they start."
    )
    return check_result("8", "Campaigns", problems.empty, summary, [("Campaigns with problems", problems.head(max_rows))])


# --- Checks 9 to 12: funnel, wholesale origin, reconciliation, unmapped channels ---------------

def funnel_problems(weekly, dataset_name):
    """Count weeks where a funnel step exceeds the step before it, or a rate is outside 0-1. Empty values are skipped."""
    rows = [{"dataset": dataset_name, "problem": "bounced_sessions > sessions", "weeks": int((weekly["bounced_sessions"] > weekly["sessions"]).sum())}]
    steps = ["sessions", "sessions_with_cart", "sessions_reached_checkout", "sessions_converted"]
    for earlier, later in zip(steps, steps[1:]):  # three step pairs
        too_big = weekly[later] > weekly[earlier]
        rows.append({"dataset": dataset_name, "problem": f"{later} > {earlier}", "weeks": int(too_big.sum())})
    for rate in ["bounce_rate", "add_to_cart_rate", "reached_checkout_rate", "cvr", "cart_to_checkout", "checkout_to_order"]:
        outside = (weekly[rate] < 0) | (weekly[rate] > 1)
        rows.append({"dataset": dataset_name, "problem": f"{rate} outside 0-1", "weeks": int(outside.sum())})
    return rows


def check_funnel(funnel_weekly, funnel_by_source_weekly):
    """Check 9: funnel steps in order, rates between 0 and 1, by-source sessions add up to sitewide sessions."""
    problem_rows = funnel_problems(funnel_weekly, "funnel_weekly") + funnel_problems(funnel_by_source_weekly, "funnel_by_source_weekly")
    problems = pd.DataFrame(problem_rows)
    by_source_sessions = funnel_by_source_weekly.groupby("week_start")["sessions"].sum().rename("by_source_sessions")
    sitewide_sessions = funnel_weekly.set_index("week_start")["sessions"].rename("sitewide_sessions")
    sessions = pd.concat([sitewide_sessions, by_source_sessions], axis=1).fillna(0).reset_index()
    sessions["difference"] = sessions["by_source_sessions"] - sessions["sitewide_sessions"]
    mismatched = sessions.loc[sessions["difference"].abs() > 1e-9]
    problem_weeks = int(problems["weeks"].sum())
    summary = f"{problem_weeks} step/rate problems; {len(mismatched)} weeks where by-source sessions differ from sitewide."
    if not mismatched.empty:
        summary += f" Largest difference: {mismatched['difference'].abs().max():,.0f} sessions."
    tables = [("Funnel step and rate problems", problems), ("Weeks where by-source sessions differ from sitewide", mismatched)]
    return check_result("9", "Funnel", problem_weeks == 0 and mismatched.empty, summary, tables)


def check_wholesale_origin(orders_wholesale, wholesale_settings):
    """Check 10: report wholesale orders not identified as Faire; fail only above the share in config."""
    by_year = non_faire_by_year(orders_wholesale)
    allowed = wholesale_settings["non_faire_max_share"]
    over = by_year.loc[by_year["non_faire_share"] > allowed]
    summary = (
        f"{int(by_year['non_faire_orders'].sum())} non-Faire orders, net sales {by_year['non_faire_net_sales'].sum():,.2f}; "
        f"{len(over)} years above the allowed share {allowed:.1%}."
    )
    return check_result("10", "Wholesale origin", over.empty, summary, [("Non-Faire wholesale orders by order year", by_year)])


def order_level_by_week_year(orders_retail, refunds_retail, orders_wholesale):
    """Order-level net sales by year of week_start x store, built the same way weekly_channel should be."""
    shipped = orders_wholesale.loc[orders_wholesale["is_fulfilled"]]
    retail_sales = pd.DataFrame({
        "year": orders_retail["week_start"].dt.year, "store": "retail",
        "amount": orders_retail["net_sales_order_basis"] + orders_retail["refunds"],
    })
    retail_returns = pd.DataFrame({"year": refunds_retail["week_start"].dt.year, "store": "retail", "amount": -refunds_retail["refund_amount"]})
    wholesale_sales = pd.DataFrame({"year": shipped["week_start"].dt.year, "store": "wholesale", "amount": shipped["net_sales_order_basis"]})
    order_level = pd.concat([retail_sales, retail_returns, wholesale_sales], ignore_index=True)
    return order_level.groupby(["year", "store"])["amount"].sum().rename("order_level_net_sales")


def check_reconciliation(weekly_channel, orders_retail, refunds_retail, orders_wholesale, tolerance_dollars):
    """Check 11: weekly_channel net sales per year (of week_start) equal the order-level data per year."""
    week_year = weekly_channel["week_start"].dt.year.rename("year")
    weekly = weekly_channel.groupby([week_year, "store"])["net_sales"].sum().rename("weekly_net_sales")
    order_level = order_level_by_week_year(orders_retail, refunds_retail, orders_wholesale)
    compared = pd.concat([weekly, order_level], axis=1).fillna(0.0).reset_index()
    compared["gap"] = compared["weekly_net_sales"] - compared["order_level_net_sales"]
    failed = compared.loc[compared["gap"].abs() > tolerance_dollars]
    summary = (
        f"{len(compared)} year x store rows; {len(failed)} differ by more than ${tolerance_dollars}; "
        f"largest gap {compared['gap'].abs().max():,.2f}."
    )
    tables = [("Weekly vs order-level net sales by year of week_start", compared)]
    return check_result("11", "Reconciliation", failed.empty, summary, tables)


def check_unmapped_channels(orders_retail, channel_settings):
    """Check 12 (prompt step 2.4): list unmapped Shopify sales channels; fail if one is above the share in config."""
    summary_table = unmapped_channel_summary(orders_retail, channel_settings)
    allowed = channel_settings["unmapped_max_share"]
    too_big = summary_table.loc[summary_table["share_of_retail_net_sales"] > allowed]
    summary = f"{len(summary_table)} unmapped sales channels; {len(too_big)} above the allowed share {allowed:.1%} of retail net sales."
    tables = [("Unmapped Shopify sales channels", summary_table)]
    return check_result("12", "Unmapped sales channels (prompt step 2.4)", too_big.empty, summary, tables)


def stop_if_any_failed(results, report_path):
    """Stop the build with one line per failed check, naming the check and the numbers."""
    failed = [result for result in results if not result["passed"]]
    if failed:
        lines = [f"Check {result['number']} ({result['name']}) failed: {result['summary']}" for result in failed]
        raise RuntimeError(
            f"Validation failed; nothing was written to data/processed/. Details in {report_path}.\n" + "\n".join(lines)
        )
