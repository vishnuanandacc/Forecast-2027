"""Week helpers. Weeks run Sunday to Saturday and are labeled by their Sunday (CLAUDE.md, Definitions)."""
import pandas as pd

THURSDAY = 3  # pandas numbers weekdays Monday=0 ... Sunday=6


def week_start(dates):
    """Return the Sunday on or before each date (dates are local dates with no timezone)."""
    days_since_sunday = (dates.dt.dayofweek + 1) % 7
    return (dates - pd.to_timedelta(days_since_sunday, unit="D")).dt.normalize()


def week_start_of(date):
    """Return the Sunday on or before a single date."""
    date = pd.Timestamp(date).normalize()
    return date - pd.Timedelta(days=(date.dayofweek + 1) % 7)


def thanksgiving_week_start(year):
    """Return the Sunday of the Sun-Sat week containing US Thanksgiving (4th Thursday of November)."""
    november_first = pd.Timestamp(year=int(year), month=11, day=1)
    days_to_first_thursday = (THURSDAY - november_first.dayofweek) % 7
    thanksgiving = november_first + pd.Timedelta(days=days_to_first_thursday + 21)
    return week_start_of(thanksgiving)


def add_week_columns(frame, week_column="week_start"):
    """Add iso_year, week_of_year and bfcm_week next to an existing week_start column.

    iso_year and week_of_year are the ISO numbers of the Monday inside the Sun-Sat week, so each week
    gets the ISO week that holds six of its seven days. bfcm_week marks the week containing Thanksgiving.
    """
    weeks = frame[week_column]
    iso_numbers = (weeks + pd.Timedelta(days=1)).dt.isocalendar()
    years = weeks.dt.year.dropna().astype(int).unique()
    bfcm_week_by_year = {year: thanksgiving_week_start(year) for year in years}  # a few years, not rows
    bfcm_week_start = weeks.dt.year.map(bfcm_week_by_year)
    is_bfcm_week = (weeks == bfcm_week_start).astype("boolean").where(weeks.notna())
    return frame.assign(
        iso_year=iso_numbers["year"].astype("Int64"),
        week_of_year=iso_numbers["week"].astype("Int64"),
        bfcm_week=is_bfcm_week,
    )


def all_weeks(first_week, last_week):
    """Return every week_start from first_week to last_week, with no gaps."""
    return pd.Series(pd.date_range(first_week, last_week, freq="7D"), name="week_start")
