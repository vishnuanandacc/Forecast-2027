"""Retail store funnel from Shopify Analytics: weekly counts first, then rates from those counts."""
import pandas as pd

from src.checkpoints import log_removed_rows
from src.loading import normalize_label, parse_dates, parse_number
from src.weeks import all_weeks, week_start

STEP_COLUMNS = [
    "sessions",
    "bounced_sessions",
    "sessions_with_cart",
    "sessions_reached_checkout",
    "sessions_converted",
]


def prepare_funnel_daily(raw_funnel, column_map, funnel_settings, store_timezone):
    """Parse a daily funnel file. Steps not in the export (mapped to null) stay empty instead of becoming zero."""
    daily = raw_funnel.copy()
    daily["date"] = parse_dates(daily["date"], store_timezone)
    for step in ["sessions", "sessions_with_cart", "sessions_reached_checkout", "sessions_converted", "bounced"]:
        is_available = column_map.get(step) is not None
        daily[step] = parse_number(daily[step], step, blank_as_zero=is_available)
    daily["bounced_sessions"] = bounced_sessions(daily["bounced"], daily["sessions"], funnel_settings["bounce_input"])
    daily["week_start"] = week_start(daily["date"])
    return daily.drop(columns="bounced")


def steps_missing_from_export(column_map):
    """Return the output step columns an export doesn't have (mapped to null in config)."""
    output_name = {"bounced": "bounced_sessions"}
    return [output_name.get(step, step) for step, source in column_map.items() if source is None]


def bounced_sessions(bounced_values, sessions, bounce_input):
    """Return bounced sessions as a count; if Shopify gives a rate, rebuild the count per day before summing."""
    if bounce_input == "count":
        return bounced_values
    if bounce_input == "rate_fraction":
        return bounced_values * sessions
    if bounce_input == "rate_percent":
        return bounced_values / 100 * sessions
    raise ValueError(f"funnel.bounce_input must be count, rate_fraction or rate_percent, not '{bounce_input}'.")


def drop_after_end_date(daily, end_date, dataset, exclusion_log):
    """Drop days after the end date and log how many rows went (funnel rows carry no sales)."""
    too_late = daily["date"] > end_date
    log_removed_rows(exclusion_log, dataset, "after_end_date", daily.loc[too_late], float("nan"))
    return daily.loc[~too_late].reset_index(drop=True)


def add_funnel_rates(weekly):
    """Add rates computed from weekly counts (never averages of daily rates); empty when a count is zero."""
    def divide(numerator, denominator):
        """Divide two weekly count columns, leaving the result empty where the denominator is zero."""
        return weekly[numerator] / weekly[denominator].where(weekly[denominator] != 0)

    return weekly.assign(
        bounce_rate=divide("bounced_sessions", "sessions"),
        add_to_cart_rate=divide("sessions_with_cart", "sessions"),
        reached_checkout_rate=divide("sessions_reached_checkout", "sessions"),
        cvr=divide("sessions_converted", "sessions"),
        cart_to_checkout=divide("sessions_reached_checkout", "sessions_with_cart"),
        checkout_to_order=divide("sessions_converted", "sessions_reached_checkout"),
    )


def build_funnel_weekly(daily):
    """Sum the sitewide daily funnel to weeks, then compute the rates."""
    # min_count=1 keeps a step empty (not zero) when the export doesn't have it.
    weekly = daily.groupby("week_start")[STEP_COLUMNS].sum(min_count=1).reset_index()
    return add_funnel_rates(weekly)


def map_session_sources(daily_by_source, funnel_settings):
    """Add session_bucket from the session source; sources not listed in config go to the 'other' bucket."""
    bucket_by_source = {}
    for bucket, sources in funnel_settings["source_buckets"].items():
        for source in sources:
            bucket_by_source[source.strip().lower()] = bucket
    bucket = normalize_label(daily_by_source["session_source"]).map(bucket_by_source)
    return daily_by_source.assign(session_bucket=bucket.fillna(funnel_settings["other_bucket"]).astype("string"))


def unmapped_source_summary(daily_by_source, funnel_settings):
    """List session sources that fell into the 'other' bucket only because config doesn't list them."""
    listed = [source.strip().lower() for sources in funnel_settings["source_buckets"].values() for source in sources]
    is_unlisted = ~normalize_label(daily_by_source["session_source"]).isin(listed)
    unlisted = daily_by_source.loc[is_unlisted]
    summary = unlisted.groupby(unlisted["session_source"].fillna("(blank)"))["sessions"].sum()
    return summary.rename("sessions").reset_index().sort_values("sessions", ascending=False)


def build_funnel_by_source_weekly(daily_by_source, sitewide_weeks, funnel_settings):
    """Sum the by-source funnel to week x source bucket, filling every bucket in every week.

    The weeks cover both the sitewide and the by-source data, so a week found in only one of them shows
    up as a mismatch in check 9 instead of being dropped.
    """
    weekly = daily_by_source.groupby(["week_start", "session_bucket"])[STEP_COLUMNS].sum(min_count=1)
    buckets = list(funnel_settings["source_buckets"]) + [funnel_settings["other_bucket"]]
    first_week = min(sitewide_weeks.min(), daily_by_source["week_start"].min())
    last_week = max(sitewide_weeks.max(), daily_by_source["week_start"].max())
    every_week_and_bucket = pd.MultiIndex.from_product(
        [all_weeks(first_week, last_week), buckets], names=["week_start", "session_bucket"]
    )
    weekly = weekly.reindex(every_week_and_bucket)
    # A bucket with no sessions in a week is a real zero; a step the export lacks stays empty.
    available_steps = [step for step in STEP_COLUMNS if daily_by_source[step].notna().any()]
    weekly[available_steps] = weekly[available_steps].fillna(0)
    weekly = weekly.reset_index().rename(columns={"session_bucket": "session_source"})
    return add_funnel_rates(weekly)
