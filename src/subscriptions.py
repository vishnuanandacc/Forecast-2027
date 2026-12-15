"""Recharge subscriptions: weekly active, new and cancelled counts, plus subscription revenue."""
import pandas as pd

from src.checkpoints import checked_merge, log_removed_rows
from src.loading import local_date, parse_number, parse_timestamps
from src.weeks import all_weeks, week_start, week_start_of


def prepare_subscriptions(raw_subscriptions, config):
    """Parse subscription dates into store-time dates and the price into a number."""
    subscriptions = raw_subscriptions.copy()
    for column in ["created_at", "cancelled_at"]:
        timestamps = parse_timestamps(subscriptions[column], config["store_timezone"], config["naive_timestamp_timezone"])
        subscriptions[column.replace("_at", "_date")] = local_date(timestamps)
    subscriptions["price"] = parse_number(subscriptions["price"], "price", blank_as_zero=False)
    return subscriptions


def drop_subscriptions_after_end(subscriptions, end_date, exclusion_log):
    """Drop subscriptions created after the end date and log them (subscriptions carry no sales)."""
    too_late = subscriptions["created_date"] > end_date
    log_removed_rows(exclusion_log, "recharge_subscriptions", "after_end_date", subscriptions.loc[too_late], float("nan"))
    return subscriptions.loc[~too_late].reset_index(drop=True)


def status_summary(subscriptions):
    """Count subscriptions by status and by whether they have a cancel date, to spot ended ones with no date."""
    has_cancel_date = subscriptions["cancelled_date"].notna().rename("has_cancel_date")
    summary = subscriptions.groupby([subscriptions["status"].fillna("(blank)"), has_cancel_date]).size()
    return summary.rename("subscriptions").reset_index()


def build_subscriptions_weekly(subscriptions, end_date, weekly_channel, subscriptions_channel):
    """Weekly active subscriptions (start and end of week), new, cancelled, cancellation rate and revenue."""
    weeks = all_weeks(week_start(subscriptions["created_date"]).min(), week_start_of(end_date))
    new_per_week = subscriptions.groupby(week_start(subscriptions["created_date"])).size()
    # Cancellations after the end date haven't happened yet as far as this build is concerned.
    cancelled = subscriptions.loc[subscriptions["cancelled_date"] <= end_date]
    cancelled_per_week = cancelled.groupby(week_start(cancelled["cancelled_date"])).size()
    weekly = pd.DataFrame({"week_start": weeks})
    weekly["new_subscriptions"] = weekly["week_start"].map(new_per_week).fillna(0).astype("int64")
    weekly["cancelled_subscriptions"] = weekly["week_start"].map(cancelled_per_week).fillna(0).astype("int64")
    weekly["active_at_week_end"] = weekly["new_subscriptions"].cumsum() - weekly["cancelled_subscriptions"].cumsum()
    weekly["active_at_week_start"] = (
        weekly["active_at_week_end"] - weekly["new_subscriptions"] + weekly["cancelled_subscriptions"]
    )
    starting = weekly["active_at_week_start"]
    weekly["cancellation_rate"] = weekly["cancelled_subscriptions"] / starting.where(starting != 0)
    return add_subscription_revenue(weekly, weekly_channel, subscriptions_channel)


def add_subscription_revenue(weekly, weekly_channel, subscriptions_channel):
    """Add net sales and orders of the Subscriptions forecast channel for each week."""
    channel_weeks = weekly_channel.loc[weekly_channel["forecast_channel"] == subscriptions_channel]
    revenue = channel_weeks[["week_start", "net_sales", "orders"]].rename(
        columns={"net_sales": "subscription_net_sales", "orders": "subscription_orders"}
    )
    weekly = checked_merge(weekly, revenue, "subscriptions weekly x weekly_channel", on="week_start", how="left")
    weekly["subscription_net_sales"] = weekly["subscription_net_sales"].fillna(0.0)
    weekly["subscription_orders"] = weekly["subscription_orders"].fillna(0).astype("int64")
    return weekly
