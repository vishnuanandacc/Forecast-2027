"""Order logic shared by the retail and wholesale stores: one row per order, exclusions, first-order history."""
import pandas as pd

from src.checkpoints import checked_merge, log_removed_rows
from src.loading import has_any_tag, is_set, parse_number


def parse_money_columns(order_lines, money_columns):
    """Turn money and unit columns into numbers. Discounts and refunds are kept as positive amounts."""
    parsed = order_lines.copy()
    for column in money_columns:  # a loop over a few columns, not rows
        parsed[column] = parse_number(parsed[column], column)
    # Shopify exports discounts and returns as negative numbers; store them as positive amounts
    # so that net sales = gross sales - discounts - refunds reads naturally.
    for column in ["discounts", "refunds"]:
        if column in parsed.columns:
            parsed[column] = parsed[column].abs()
    return parsed


def aggregate_to_orders(order_lines, sum_columns):
    """Collapse rows to one per order_id: add up money and units, keep the first non-blank value of the rest.

    Works for exports with one row per order (nothing changes) and for one row per line item.
    """
    other_columns = [column for column in order_lines.columns if column not in sum_columns + ["order_id"]]
    grouped = order_lines.groupby("order_id", sort=True, dropna=False)
    summed = grouped[sum_columns].sum()
    first_values = grouped[other_columns].first()
    return summed.join(first_values).reset_index()


def exclusion_rules(orders, exclusion_settings, end_date):
    """Return the exclusion rules shared by both stores as (reason, rows it applies to), in order.

    after_end_date comes first: an order outside the period is excluded for that reason whatever else
    applies, so it is never added back when comparing to Shopify's reports for the period.
    """
    sales_before_returns = orders["gross_sales"] - orders["discounts"]
    is_zero_dollar = has_any_tag(orders["tags"], exclusion_settings["zero_dollar_tags"])
    if exclusion_settings["zero_dollar_full_discount"]:
        # Replacements and gifts are often entered as a 100% discount instead of being tagged.
        is_zero_dollar = is_zero_dollar | (sales_before_returns <= 0)
    return [
        ("after_end_date", orders["order_date"] > end_date),
        ("test", is_set(orders["test"]) | has_any_tag(orders["tags"], exclusion_settings["test_tags"])),
        ("cancelled", is_set(orders["cancelled_at"])),
        ("zero_dollar", is_zero_dollar),
        ("employee", has_any_tag(orders["tags"], exclusion_settings["employee_tags"])),
    ]


def split_excluded(orders, rules):
    """Give each order the first exclusion reason that applies; return (kept orders, excluded orders)."""
    reason = pd.Series(pd.NA, index=orders.index, dtype="string")
    for reason_name, applies in rules:  # a loop over a handful of rules, not rows
        reason = reason.mask(reason.isna() & applies.fillna(False).astype(bool), reason_name)
    kept = orders.loc[reason.isna()].reset_index(drop=True)
    excluded = orders.loc[reason.notna()].assign(exclusion_reason=reason[reason.notna()])
    return kept, excluded.reset_index(drop=True)


def log_order_exclusions(exclusion_log, dataset, excluded, rules):
    """Checkpoint 2: log rows and order-basis net sales removed for every rule, including rules that removed nothing."""
    for reason_name, _ in rules:
        removed = excluded.loc[excluded["exclusion_reason"] == reason_name]
        log_removed_rows(exclusion_log, dataset, reason_name, removed, removed["net_sales_order_basis"].sum())


def first_orders(orders, key_column, extra_columns):
    """Return each customer's first order: the earliest created_at, ties broken by order_id."""
    with_key = orders.loc[orders[key_column].notna(), [key_column, "created_at", "order_id", "order_date"] + extra_columns]
    in_order = with_key.sort_values([key_column, "created_at", "order_id"])
    return in_order.drop_duplicates(subset=key_column, keep="first")


def add_order_history(orders, key_column, new_flag_column, bucket_column, bucket_settings, extra_first_columns=None):
    """Add first_order_date, a new-customer flag and an age bucket to every order with a key.

    Uses the full order history passed in, never one pulled year. Orders with no key get empty values.
    extra_first_columns maps a column of the first order to the name it gets on every order.
    """
    extra_first_columns = extra_first_columns or {}
    first = first_orders(orders, key_column, list(extra_first_columns))
    first = first.rename(columns={"order_id": "first_order_id", "order_date": "first_order_date", **extra_first_columns})
    first = first.drop(columns="created_at")
    with_history = checked_merge(orders, first, f"orders x first order per {key_column}", on=key_column, how="left")
    has_key = with_history[key_column].notna()
    is_first = (with_history["order_id"] == with_history["first_order_id"]).astype("boolean").where(has_key)
    days_since_first = (with_history["order_date"] - with_history["first_order_date"]).dt.days
    with_history[new_flag_column] = is_first
    with_history[bucket_column] = age_bucket(is_first, days_since_first, bucket_settings)
    return with_history.drop(columns="first_order_id")


def age_bucket(is_first_order, days_since_first, bucket_settings):
    """Label each order first_order, year_1, year_2 or year_3_plus by days since the customer's first order."""
    bucket = pd.Series("year_3_plus", index=is_first_order.index, dtype="string")
    bucket = bucket.mask(days_since_first < bucket_settings["year_2_max_days"], "year_2")
    bucket = bucket.mask(days_since_first < bucket_settings["year_1_max_days"], "year_1")
    bucket = bucket.mask(is_first_order.fillna(False).astype(bool), "first_order")
    return bucket.where(is_first_order.notna())
