"""Campaign calendar: final treatment per campaign, expanded to Sun-Sat weeks per campaign group."""
import pandas as pd

from src.checkpoints import log_removed_rows
from src.loading import normalize_label, parse_dates
from src.weeks import all_weeks, week_start


def prepare_campaigns(raw_campaigns, store_timezone):
    """Parse dates, fill a blank end date with the start date (a one-day campaign) and set the final treatment."""
    campaigns = raw_campaigns.copy().reset_index(drop=True)
    for column in ["campaign", "group", "treatment_auto", "treatment_override"]:
        campaigns[column] = campaigns[column].astype("string").str.strip().replace("", pd.NA)
    campaigns["start_date"] = parse_dates(campaigns["start_date"], store_timezone)
    campaigns["end_date"] = parse_dates(campaigns["end_date"], store_timezone)
    campaigns["end_date"] = campaigns["end_date"].fillna(campaigns["start_date"])
    # Final treatment = the override if set, otherwise the automatic (group default) treatment.
    campaigns["treatment"] = campaigns["treatment_override"].fillna(campaigns["treatment_auto"])
    campaigns["campaign_row"] = campaigns.index
    return campaigns


def drop_excluded_campaigns(campaigns, campaign_settings, exclusion_log):
    """Drop campaigns whose final treatment is listed as excluded in config, and log them."""
    excluded_treatments = [treatment.strip().lower() for treatment in campaign_settings["excluded_treatments"]]
    is_excluded = normalize_label(campaigns["treatment"]).isin(excluded_treatments).fillna(False).astype(bool)
    log_removed_rows(exclusion_log, "campaigns", "excluded_treatment", campaigns.loc[is_excluded], float("nan"))
    return campaigns.loc[~is_excluded].reset_index(drop=True)


def is_valid_campaign(campaigns, campaign_settings):
    """True for campaigns with a valid group, a start date, and an end date not before the start date."""
    has_group = campaigns["group"].notna()
    if campaign_settings["valid_groups"]:
        has_group = has_group & campaigns["group"].isin(campaign_settings["valid_groups"])
    has_dates = campaigns["start_date"].notna() & (campaigns["end_date"] >= campaigns["start_date"])
    return (has_group & has_dates).fillna(False).astype(bool)


def campaign_days(campaigns):
    """Return one row per campaign per day it runs, with the week that day falls in."""
    days_running = (campaigns["end_date"] - campaigns["start_date"]).dt.days + 1
    one_row_per_day = campaigns.loc[campaigns.index.repeat(days_running)].copy()
    day_number = one_row_per_day.groupby(level=0).cumcount()
    one_row_per_day["day"] = one_row_per_day["start_date"] + pd.to_timedelta(day_number, unit="D")
    one_row_per_day["week_start"] = week_start(one_row_per_day["day"])
    return one_row_per_day.reset_index(drop=True)


def join_sorted_unique(values):
    """Join the distinct values of a column into one sorted, '; '-separated string."""
    return "; ".join(sorted(values.dropna().unique()))


def build_campaigns_weekly(campaigns, campaign_settings, first_week, last_week):
    """One row per week x campaign group: active, days_active, n_campaigns, treatment and campaign list.

    Weeks run from the earlier of first_week and the first campaign to the later of last_week and the
    last campaign, so planned future campaigns are kept. Invalid campaigns are left out here and
    reported by check 8.
    """
    valid = campaigns.loc[is_valid_campaign(campaigns, campaign_settings)]
    days = campaign_days(valid)
    by_week = days.groupby(["week_start", "group"]).agg(
        days_active=("day", "nunique"),
        n_campaigns=("campaign_row", "nunique"),
        treatment=("treatment", join_sorted_unique),
        campaign_list=("campaign", join_sorted_unique),
    )
    weeks = all_weeks(min(first_week, days["week_start"].min()), max(last_week, days["week_start"].max()))
    groups = sorted(valid["group"].unique())
    every_week_and_group = pd.MultiIndex.from_product([weeks, groups], names=["week_start", "group"])
    weekly = by_week.reindex(every_week_and_group)
    weekly[["days_active", "n_campaigns"]] = weekly[["days_active", "n_campaigns"]].fillna(0).astype("int64")
    weekly["active"] = (weekly["days_active"] > 0).astype("int64")
    weekly = weekly.reset_index().rename(columns={"group": "campaign_group"})
    return weekly
