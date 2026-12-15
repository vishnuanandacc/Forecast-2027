"""Retail store: orders, Amazon tagging, forecast channels, customer history and refunds."""
import pandas as pd

from src.checkpoints import checked_merge, log_removed_rows
from src.loading import has_any_tag, local_date, normalize_label, parse_number, parse_timestamps
from src.orders import add_order_history, aggregate_to_orders, exclusion_rules, parse_money_columns
from src.weeks import week_start

RETAIL_SUM_COLUMNS = ["gross_sales", "discounts", "net_sales", "refunds", "units"]


def prepare_retail_orders(raw_orders, config):
    """Turn raw retail rows into one row per order with numbers, store-time timestamps and a week."""
    order_lines = parse_money_columns(raw_orders, RETAIL_SUM_COLUMNS)
    orders = aggregate_to_orders(order_lines, RETAIL_SUM_COLUMNS)
    orders = orders.rename(columns={"net_sales": "net_sales_order_basis"})
    orders["created_at"] = parse_timestamps(
        orders["created_at"], config["store_timezone"], config["naive_timestamp_timezone"]
    )
    orders["order_date"] = local_date(orders["created_at"])
    orders["week_start"] = week_start(orders["order_date"])
    return orders


def retail_exclusion_rules(orders, exclusion_settings, end_date):
    """Return the retail exclusion rules in order: the shared rules plus wholesale draft orders."""
    rules = exclusion_rules(orders, exclusion_settings, end_date)
    draft_settings = exclusion_settings["wholesale_draft"]
    is_wholesale_draft = has_any_tag(orders["tags"], draft_settings["tags"])
    if draft_settings["sales_channels"]:
        allowed_channels = [channel.strip().lower() for channel in draft_settings["sales_channels"]]
        is_wholesale_draft = is_wholesale_draft & normalize_label(orders["sales_channel"]).isin(allowed_channels)
    rules.append(("wholesale_draft", is_wholesale_draft))
    return rules


def normalize_link(values):
    """Make Amazon link values comparable: text, trimmed, lowercase, without a leading '#'."""
    return normalize_label(values).str.lstrip("#")


def tag_amazon_orders(orders, amazon_orders, link_field):
    """Set is_amazon on retail orders whose link field matches the Amazon export.

    Amazon orders lose their customer key: Amazon masks buyer emails, so they stay out of customer logic.
    """
    amazon_links = pd.DataFrame({"link": normalize_link(amazon_orders["link_value"])})
    amazon_links = amazon_links.dropna().drop_duplicates()
    amazon_links["is_amazon"] = True
    with_link = orders.assign(link=normalize_link(orders[link_field]))
    tagged = checked_merge(with_link, amazon_links, "retail orders x Amazon export", on="link", how="left")
    tagged["is_amazon"] = tagged["is_amazon"].astype("boolean").fillna(False).astype(bool)
    tagged["customer_key"] = tagged["customer_key"].mask(tagged["is_amazon"])
    return tagged.drop(columns="link")


def amazon_match_summary(amazon_orders, kept_orders, excluded_orders, link_field):
    """Describe the Amazon match: status of each Amazon order and matched orders by month."""
    amazon = amazon_orders[["amazon_order_id", "link_value"]].drop_duplicates().copy()
    amazon["link"] = normalize_link(amazon["link_value"])
    excluded_links = excluded_orders.assign(link=normalize_link(excluded_orders[link_field]))
    reason_by_link = excluded_links.drop_duplicates("link").set_index("link")["exclusion_reason"]
    amazon["match_status"] = "not found in Shopify orders"
    amazon.loc[amazon["link"].isin(reason_by_link.index), "match_status"] = "matched an excluded order"
    amazon.loc[amazon["link"].isin(normalize_link(kept_orders[link_field])), "match_status"] = "matched a kept order"
    amazon["excluded_as"] = amazon["link"].map(reason_by_link).where(amazon["match_status"] == "matched an excluded order")
    status_counts = amazon.groupby("match_status").size().rename("amazon_orders").reset_index()
    matched = kept_orders.loc[kept_orders["is_amazon"]]
    matched_by_month = matched.groupby(matched["order_date"].dt.to_period("M").astype(str)).size()
    unmatched = amazon.loc[amazon["match_status"] != "matched a kept order", ["amazon_order_id", "match_status", "excluded_as"]]
    return {
        "status_counts": status_counts,
        "matched_by_month": matched_by_month.rename("amazon_orders").rename_axis("month").reset_index(),
        "unmatched": unmatched.sort_values("amazon_order_id").reset_index(drop=True),
    }


def map_retail_channels(orders, channel_settings):
    """Add forecast_channel from the Shopify sales channel; Amazon orders always go to the Amazon channel."""
    forecast_by_shopify_channel = {}
    for forecast_channel, shopify_channels in channel_settings["retail_mapping"].items():
        for shopify_channel in shopify_channels:
            forecast_by_shopify_channel[shopify_channel.strip().lower()] = forecast_channel
    forecast = normalize_label(orders["sales_channel"]).map(forecast_by_shopify_channel)
    # Channels not in config keep a visible label instead of being folded into another channel.
    forecast = forecast.fillna(channel_settings["unmapped_label"])
    forecast = forecast.mask(orders["is_amazon"], channel_settings["amazon_channel"])
    return orders.assign(forecast_channel=forecast.astype("string"))


def unmapped_channel_summary(orders, channel_settings):
    """List Shopify sales channels with no forecast channel: orders, net sales and share of retail net sales."""
    unmapped = orders.loc[orders["forecast_channel"] == channel_settings["unmapped_label"]]
    summary = unmapped.groupby(unmapped["sales_channel"].fillna("(blank)")).agg(
        orders=("order_id", "size"), net_sales_order_basis=("net_sales_order_basis", "sum")
    )
    summary["share_of_retail_net_sales"] = summary["net_sales_order_basis"] / orders["net_sales_order_basis"].sum()
    return summary.reset_index()


def add_customer_history(orders, bucket_settings):
    """Add first order date, new-customer flag, age bucket, cohort quarter and first-touch source.

    Uses the full history of kept retail orders across all DTC channels; Amazon orders have no key so
    they are left out.
    """
    with_history = add_order_history(
        orders,
        key_column="customer_key",
        new_flag_column="is_new_customer",
        bucket_column="customer_age_bucket",
        bucket_settings=bucket_settings,
        extra_first_columns={"source": "first_touch_source"},
    )
    with_history["cohort_quarter"] = with_history["first_order_date"].dt.to_period("Q").astype("string")
    with_history["cohort_quarter"] = with_history["cohort_quarter"].mask(with_history["first_order_date"].isna())
    return with_history


def prepare_refunds(raw_refunds, config):
    """Turn raw refund rows into numbers and store-time dates, each with the week it was processed."""
    refunds = raw_refunds[["order_id", "refunded_at", "refund_amount"]].copy()
    # Returns are exported as negative numbers; store them as positive amounts.
    refunds["refund_amount"] = parse_number(refunds["refund_amount"], "refund_amount").abs()
    refunds["refunded_at"] = parse_timestamps(
        refunds["refunded_at"], config["store_timezone"], config["naive_timestamp_timezone"]
    )
    refunds["refund_date"] = local_date(refunds["refunded_at"])
    refunds["week_start"] = week_start(refunds["refund_date"])
    return refunds


def split_refunds(refunds, kept_orders, excluded_orders, end_date):
    """Give each refund an exclusion reason (or none), first that applies: after the end date, its order
    was excluded, or its order isn't in the extract.
    """
    reason = pd.Series(pd.NA, index=refunds.index, dtype="string")
    reason = reason.mask(refunds["refund_date"] > end_date, "after_end_date")
    order_reason = refunds["order_id"].map(excluded_orders.set_index("order_id")["exclusion_reason"])
    reason = reason.fillna("order excluded: " + order_reason.astype("string"))
    has_no_order = reason.isna() & ~refunds["order_id"].isin(kept_orders["order_id"])
    reason = reason.mask(has_no_order, "refund_without_order")
    kept = refunds.loc[reason.isna()].reset_index(drop=True)
    excluded = refunds.loc[reason.notna()].assign(exclusion_reason=reason[reason.notna()])
    return kept, excluded.reset_index(drop=True)


def log_refund_exclusions(exclusion_log, excluded_refunds, order_rule_names):
    """Checkpoint 2: log removed refunds by reason. Removing a refund raises net sales, so the amount is negative."""
    reasons = ["after_end_date"] + [f"order excluded: {name}" for name in order_rule_names] + ["refund_without_order"]
    for reason in reasons:
        removed = excluded_refunds.loc[excluded_refunds["exclusion_reason"] == reason]
        log_removed_rows(exclusion_log, "retail_refunds", reason, removed, -removed["refund_amount"].sum())


def attach_order_fields(refunds, orders):
    """Give each refund its order's channel and customer fields, so returns land in the right channel."""
    order_fields = orders[
        ["order_id", "sales_channel", "forecast_channel", "is_amazon", "is_new_customer", "customer_age_bucket"]
    ]
    return checked_merge(refunds, order_fields, "refunds x orders", on="order_id", how="left")
