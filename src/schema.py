"""Schema of every processed dataset. The data dictionary is generated from this, and every output is
shaped to it before saving, so the two can't drift apart.

Column entries are (name, type, definition, source). Types: string, date, timestamp, integer, number, boolean.
Dates are local dates in the store timezone, stored as midnight with no timezone. Timestamps carry the
store timezone.
"""
import pandas as pd

WEEK_COLUMNS = [
    ("week_start", "date", "Sunday that starts the Sun-Sat week.", "derived"),
    ("iso_year", "integer", "ISO year of the Monday inside the week.", "derived (src/weeks.py)"),
    ("week_of_year", "integer", "ISO week number of the Monday inside the week.", "derived (src/weeks.py)"),
    ("bfcm_week", "boolean", "True for the Sun-Sat week containing US Thanksgiving.", "derived (src/weeks.py)"),
]

NO_KEY_NOTE = "Empty for Amazon orders and orders with no email."
BUCKETS = "first_order; year_1 (under config year_1_max_days since the first order); year_2 (under year_2_max_days); year_3_plus."

SCHEMA = {
    "orders_retail": {
        "grain": "One row per retail store order kept after exclusions, full history up to the end date.",
        "key": ["order_id"],
        "series": None,
        "columns": [
            ("order_id", "string", "Shopify order ID.", "retail_orders"),
            ("created_at", "timestamp", "When the order was placed, store timezone.", "retail_orders"),
            ("order_date", "date", "Date of created_at. Retail revenue is dated on this.", "derived"),
            *WEEK_COLUMNS,
            ("sales_channel", "string", "Shopify sales channel as exported.", "retail_orders"),
            ("forecast_channel", "string", "Website, Subscriptions, Warehouse (POS), Amazon, or the unmapped label for channels not in config.", "config channels.retail_mapping; Amazon match"),
            ("is_amazon", "boolean", "True if the order matched the Amazon export on the link field in config.", "amazon_orders"),
            ("financial_status", "string", "Shopify financial status.", "retail_orders"),
            ("customer_key", "string", f"Salted SHA-256 of the lowercased, trimmed email. {NO_KEY_NOTE}", "retail_orders (email, scrambled)"),
            ("is_new_customer", "boolean", f"True if this is the customer's first-ever kept retail order (full history, all DTC channels; ties broken by order_id). {NO_KEY_NOTE}", "derived"),
            ("customer_age_bucket", "string", f"Customer age at this order: {BUCKETS} {NO_KEY_NOTE}", "derived"),
            ("first_order_date", "date", f"Date of the customer's first order. {NO_KEY_NOTE}", "derived"),
            ("cohort_quarter", "string", f"Quarter of first_order_date, like 2024Q3. {NO_KEY_NOTE}", "derived"),
            ("first_touch_source", "string", "Source/landing site/UTM of the customer's first order, as exported. Stored for a later attribution audit; not used yet. Empty if the export lacks it.", "retail_orders"),
            ("gross_sales", "number", "Gross product sales.", "retail_orders"),
            ("discounts", "number", "Discounts, as a positive amount.", "retail_orders"),
            ("refunds", "number", "All returns on this order, whenever processed, as a positive amount.", "retail_orders"),
            ("net_sales_order_basis", "number", "Shopify net sales with returns netted against this order (gross - discounts - refunds).", "retail_orders"),
            ("units", "number", "Units on the order.", "retail_orders"),
        ],
    },
    "refunds_retail": {
        "grain": "One row per retail refund record of a kept order, dated on the day it was processed.",
        "key": None,
        "series": None,
        "columns": [
            ("order_id", "string", "Shopify order ID of the refunded order.", "retail_refunds"),
            ("refunded_at", "timestamp", "When the refund was processed, store timezone.", "retail_refunds"),
            ("refund_date", "date", "Date of refunded_at. Shopify books returns on this date.", "derived"),
            *WEEK_COLUMNS,
            ("refund_amount", "number", "Returns value subtracted in Shopify net sales, as a positive amount.", "retail_refunds"),
            ("sales_channel", "string", "Sales channel of the refunded order.", "orders_retail"),
            ("forecast_channel", "string", "Forecast channel of the refunded order.", "orders_retail"),
            ("is_amazon", "boolean", "True if the refunded order is an Amazon order.", "orders_retail"),
            ("is_new_customer", "boolean", "is_new_customer of the refunded order.", "orders_retail"),
            ("customer_age_bucket", "string", "customer_age_bucket of the refunded order.", "orders_retail"),
        ],
    },
    "orders_wholesale": {
        "grain": "One row per wholesale store order kept after exclusions, full history up to the end date.",
        "key": ["order_id"],
        "series": None,
        "columns": [
            ("order_id", "string", "Shopify order ID (wholesale store).", "wholesale_orders"),
            ("created_at", "timestamp", "When the order was placed, store timezone.", "wholesale_orders"),
            ("order_date", "date", "Date of created_at.", "derived"),
            ("fulfilled_at", "timestamp", "When the order was fulfilled, store timezone, as exported.", "wholesale_orders"),
            ("ship_date", "date", "Date of fulfilled_at. Wholesale revenue is dated on this. Empty if not shipped by the end date.", "derived"),
            ("is_fulfilled", "boolean", "True if the order shipped on or before the end date.", "derived"),
            ("week_start", "date", "Sunday of the ship week. Empty if not shipped by the end date.", "derived"),
            *WEEK_COLUMNS[1:],
            ("sales_channel", "string", "Shopify sales channel as exported.", "wholesale_orders"),
            ("forecast_channel", "string", "Always Wholesale.", "config channels.wholesale_channel"),
            ("is_faire", "boolean", "True if the order matches the Faire rule in config (wholesale.faire_rule).", "wholesale_orders"),
            ("retailer_key", "string", "Salted SHA-256 of the lowercased, trimmed retailer email. Empty if no email.", "wholesale_orders (email, scrambled)"),
            ("is_new_retailer", "boolean", "True if this is the retailer's first-ever kept wholesale order (by order time; ties broken by order_id).", "derived"),
            ("retailer_age_bucket", "string", f"Retailer age at this order: {BUCKETS}", "derived"),
            ("first_order_date", "date", "Order date of the retailer's first order.", "derived"),
            ("gross_sales", "number", "Gross product sales.", "wholesale_orders"),
            ("discounts", "number", "Discounts, as a positive amount.", "wholesale_orders"),
            ("refunds", "number", "Returns netted on the order: gross - discounts - net sales. There is no wholesale refunds extract.", "derived"),
            ("net_sales_order_basis", "number", "Shopify net sales of the order.", "wholesale_orders"),
            ("units", "number", "Units on the order.", "wholesale_orders"),
        ],
    },
    "weekly_channel": {
        "grain": "One row per week x forecast channel, retail and wholesale, every week from first activity to the end date's week (zeros where nothing happened).",
        "key": ["week_start", "forecast_channel"],
        "series": "forecast_channel",
        "columns": [
            *WEEK_COLUMNS,
            ("store", "string", "retail or wholesale.", "derived"),
            ("forecast_channel", "string", "Forecast channel.", "orders_retail / orders_wholesale"),
            ("net_sales", "number", "Retail: Shopify basis = sales before returns in the order's week minus refunds in the refund's week; matches Shopify's reports. Wholesale: order-basis net sales in the ship week (no refund dates exist).", "orders + refunds"),
            ("net_sales_order_basis", "number", "Net sales with returns netted on the order, in the order's week (wholesale: ship week).", "orders"),
            ("gross_sales", "number", "Gross sales in the order's week (wholesale: ship week).", "orders"),
            ("discounts", "number", "Discounts in the order's week (wholesale: ship week).", "orders"),
            ("refunds", "number", "Retail: refunds processed in this week. Wholesale: returns netted on orders shipped this week.", "refunds_retail / orders_wholesale"),
            ("orders", "integer", "Orders placed this week (wholesale: shipped this week).", "orders"),
            ("units", "number", "Units on those orders.", "orders"),
            ("aov", "number", "net_sales / orders. Empty when orders is 0.", "derived"),
            ("units_per_order", "number", "units / orders. Empty when orders is 0.", "derived"),
            ("new_customers", "integer", "Retail only (empty for Amazon and Wholesale): orders that were a customer's first order.", "orders_retail"),
            ("returning_customers", "integer", "Retail only: distinct customers with a returning order this week.", "orders_retail"),
            ("new_customer_net_sales", "number", "Retail only: net_sales (Shopify basis) from first orders; their later refunds count in the refund week.", "orders_retail + refunds_retail"),
            ("returning_net_sales", "number", "Retail only: net_sales (Shopify basis) from returning orders. new + returning can be less than net_sales by orders with no email.", "orders_retail + refunds_retail"),
            ("returning_orders_year_1", "integer", "Retail only: returning orders from customers in year_1.", "orders_retail"),
            ("returning_orders_year_2", "integer", "Retail only: returning orders from customers in year_2.", "orders_retail"),
            ("returning_orders_year_3_plus", "integer", "Retail only: returning orders from customers in year_3_plus.", "orders_retail"),
            ("active_retailers", "integer", "Wholesale only: distinct retailers with an order shipped this week.", "orders_wholesale"),
            ("new_retailers", "integer", "Wholesale only: shipped orders that were a retailer's first order.", "orders_wholesale"),
            ("reorder_retailers", "integer", "Wholesale only: distinct retailers with a repeat order shipped this week.", "orders_wholesale"),
            ("non_faire_net_sales", "number", "Wholesale only: net sales of shipped orders not identified as Faire (expected 0).", "orders_wholesale"),
        ],
    },
    "funnel_weekly": {
        "grain": "One row per week, retail store sitewide funnel from Shopify Analytics.",
        "key": ["week_start"],
        "series": None,
        "columns": [
            *WEEK_COLUMNS,
            ("sessions", "number", "Sessions.", "funnel_daily"),
            ("bounced_sessions", "number", "Bounced sessions. Rebuilt per day as rate x sessions if Shopify gives only a rate.", "funnel_daily"),
            ("sessions_with_cart", "number", "Sessions with an add to cart.", "funnel_daily"),
            ("sessions_reached_checkout", "number", "Sessions that reached checkout.", "funnel_daily"),
            ("sessions_converted", "number", "Sessions that converted.", "funnel_daily"),
            ("bounce_rate", "number", "bounced_sessions / sessions, from weekly counts.", "derived"),
            ("add_to_cart_rate", "number", "sessions_with_cart / sessions.", "derived"),
            ("reached_checkout_rate", "number", "sessions_reached_checkout / sessions.", "derived"),
            ("cvr", "number", "sessions_converted / sessions.", "derived"),
            ("cart_to_checkout", "number", "sessions_reached_checkout / sessions_with_cart.", "derived"),
            ("checkout_to_order", "number", "sessions_converted / sessions_reached_checkout.", "derived"),
        ],
    },
    "funnel_by_source_weekly": {
        "grain": "One row per week x session source bucket (config funnel.source_buckets), every bucket in every week.",
        "key": ["week_start", "session_source"],
        "series": "session_source",
        "columns": [
            *WEEK_COLUMNS,
            ("session_source", "string", "Session source bucket: where the visit came from (not order attribution).", "funnel_by_source_daily + config"),
            ("sessions", "number", "Sessions.", "funnel_by_source_daily"),
            ("bounced_sessions", "number", "Bounced sessions.", "funnel_by_source_daily"),
            ("sessions_with_cart", "number", "Sessions with an add to cart.", "funnel_by_source_daily"),
            ("sessions_reached_checkout", "number", "Sessions that reached checkout.", "funnel_by_source_daily"),
            ("sessions_converted", "number", "Sessions that converted.", "funnel_by_source_daily"),
            ("bounce_rate", "number", "bounced_sessions / sessions. Empty when sessions is 0.", "derived"),
            ("add_to_cart_rate", "number", "sessions_with_cart / sessions.", "derived"),
            ("reached_checkout_rate", "number", "sessions_reached_checkout / sessions.", "derived"),
            ("cvr", "number", "sessions_converted / sessions.", "derived"),
            ("cart_to_checkout", "number", "sessions_reached_checkout / sessions_with_cart.", "derived"),
            ("checkout_to_order", "number", "sessions_converted / sessions_reached_checkout.", "derived"),
        ],
    },
    "subscriptions_weekly": {
        "grain": "One row per week, from the first Recharge subscription to the end date's week.",
        "key": ["week_start"],
        "series": None,
        "columns": [
            *WEEK_COLUMNS,
            ("active_at_week_start", "integer", "Subscriptions active at the start of the week.", "recharge_subscriptions"),
            ("active_at_week_end", "integer", "Subscriptions active at the end of the week (created, not yet cancelled).", "recharge_subscriptions"),
            ("new_subscriptions", "integer", "Subscriptions created this week.", "recharge_subscriptions"),
            ("cancelled_subscriptions", "integer", "Subscriptions cancelled this week.", "recharge_subscriptions"),
            ("cancellation_rate", "number", "cancelled_subscriptions / active_at_week_start. Empty when no subscription was active.", "derived"),
            ("subscription_orders", "integer", "Retail orders in the Subscriptions channel this week.", "weekly_channel"),
            ("subscription_net_sales", "number", "net_sales (Shopify basis) of the Subscriptions channel this week.", "weekly_channel"),
        ],
    },
    "campaigns_weekly": {
        "grain": "One row per week x campaign group, every group in every week from the first data or campaign week to the last.",
        "key": ["week_start", "campaign_group"],
        "series": "campaign_group",
        "columns": [
            *WEEK_COLUMNS,
            ("campaign_group", "string", "Campaign group.", "campaigns"),
            ("active", "integer", "1 if any campaign of the group runs on any day of the week, else 0.", "derived"),
            ("days_active", "integer", "Days of the week (0-7) with at least one campaign of the group running.", "derived"),
            ("n_campaigns", "integer", "Campaigns of the group running during the week.", "derived"),
            ("treatment", "string", "Final treatment (override if set, else automatic). Several are joined with '; '.", "campaigns"),
            ("campaign_list", "string", "Campaigns of the group running during the week, joined with '; '.", "campaigns"),
        ],
    },
    "asp_weekly": {
        "grain": "One row per week from the ASP export, aligned to the Sun-Sat week.",
        "key": ["week_start"],
        "series": None,
        "columns": [
            *WEEK_COLUMNS,
            ("asp", "number", "Average selling price as given by the ASP tool.", "asp_weekly"),
        ],
    },
}


def column_names(dataset_name):
    """Return the column names of a dataset in schema order."""
    return [column[0] for column in SCHEMA[dataset_name]["columns"]]


def conform_to_schema(frame, dataset_name):
    """Keep exactly the schema's columns, in order, with the schema's types; stop if a column is missing."""
    columns = SCHEMA[dataset_name]["columns"]
    missing = [name for name, *_ in columns if name not in frame.columns]
    if missing:
        raise KeyError(f"{dataset_name} is missing schema columns {missing} (src/schema.py).")
    shaped = frame[[name for name, *_ in columns]].copy()
    for name, column_type, *_ in columns:  # a loop over columns, not rows
        if column_type == "string":
            shaped[name] = shaped[name].astype("string")
        elif column_type == "date":
            shaped[name] = pd.to_datetime(shaped[name]).astype("datetime64[ns]")
        elif column_type == "integer":
            shaped[name] = shaped[name].astype("Int64")
        elif column_type == "number":
            shaped[name] = shaped[name].astype("float64")
        elif column_type == "boolean":
            shaped[name] = shaped[name].astype("boolean")
    return shaped.reset_index(drop=True)
