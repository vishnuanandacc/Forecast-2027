"""Read raw extracts and turn their text columns into numbers, timestamps, dates and flags."""
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src.checkpoints import require_columns

# Values that mean "not set" in a flag or timestamp column (for example test = false, cancelled_at blank).
NOT_SET_WORDS = ["", "false", "f", "no", "n", "0", "none", "null", "nan"]

# A timestamp string that ends in a UTC offset such as "Z", "-05:00" or "-0500".
OFFSET_AT_END = r"(?:Z|[+-]\d{2}:?\d{2})$"


def find_raw_files(raw_dir, pattern):
    """Return the raw files matching a pattern, sorted by name so the load order never changes."""
    return sorted(Path(raw_dir).glob(pattern))


def read_raw_file(raw_dir, input_name, file_settings, column_map):
    """Load every file for one raw input, keeping only the mapped columns under their code names.

    Returns None when an optional input has no file. Columns not listed in config are never kept,
    so names, addresses and phone numbers in the export don't enter the build.
    """
    paths = find_raw_files(raw_dir, file_settings["pattern"])
    if len(paths) == 0:
        if file_settings["required"]:
            raise FileNotFoundError(
                f"No file matching '{file_settings['pattern']}' in {raw_dir} (needed for {input_name})."
            )
        return None
    frames = []
    for path in paths:  # one pass per file, not per row
        frame = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
        frame.columns = frame.columns.str.strip()
        frame = select_mapped_columns(frame, column_map, path.name)
        frame["source_file"] = path.name
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def select_mapped_columns(frame, column_map, file_label):
    """Check that every mapped column exists (checkpoint 1), then keep only those under their code names."""
    mapped = {code_name: source for code_name, source in column_map.items() if source is not None}
    require_columns(frame, list(mapped.values()), file_label)
    selected = pd.DataFrame({code_name: frame[source] for code_name, source in mapped.items()})
    for code_name, source in column_map.items():
        if source is None:
            # Not in this export: keep the column so later steps see a consistent shape.
            selected[code_name] = pd.Series(pd.NA, index=frame.index, dtype="string")
    return selected


def ids_in_several_files(raw_rows, id_column):
    """Count ids that appear in more than one raw file (overlapping pulls would double count them)."""
    files_per_id = raw_rows.groupby(id_column)["source_file"].nunique()
    return int((files_per_id > 1).sum())


def parse_number(values, column_name, blank_as_zero=True):
    """Turn text like '$1,234.50' into numbers; stop with the column name if a value isn't a number."""
    text = values.astype("string").str.replace(r"[$,\s]", "", regex=True)
    try:
        numbers = pd.to_numeric(text, errors="raise").astype("float64")
    except (ValueError, TypeError) as error:
        raise ValueError(f"Column '{column_name}' has a value that isn't a number: {error}") from error
    if blank_as_zero:
        numbers = numbers.fillna(0.0)
    return numbers


def parse_timestamps(values, store_timezone, naive_timezone):
    """Parse timestamps and convert them to the store timezone.

    Values with a UTC offset keep their offset; values without one are read in naive_timezone.
    Blanks stay empty (NaT).
    """
    text = values.astype("string").str.strip()
    has_offset = text.str.contains(OFFSET_AT_END, regex=True).fillna(False).astype(bool)
    with_offset = pd.to_datetime(text[has_offset], utc=True)
    without_offset = pd.to_datetime(text[~has_offset])
    # On the one ambiguous hour each autumn, read the time as standard time rather than leaving it empty.
    standard_time = np.zeros(len(without_offset), dtype=bool)
    without_offset = without_offset.dt.tz_localize(
        naive_timezone, ambiguous=standard_time, nonexistent="shift_forward"
    ).dt.tz_convert("UTC")
    combined = pd.concat([with_offset, without_offset]).reindex(values.index)
    return combined.dt.tz_convert(store_timezone)


def local_date(timestamps):
    """Return the calendar date (midnight, no timezone) of timestamps already in the store timezone."""
    return timestamps.dt.tz_localize(None).dt.normalize()


def parse_dates(values, store_timezone):
    """Parse date columns (such as a report date) to midnight with no timezone; blanks stay empty."""
    parsed = pd.to_datetime(values.astype("string").str.strip())
    if parsed.dt.tz is not None:
        parsed = parsed.dt.tz_convert(store_timezone).dt.tz_localize(None)
    return parsed.dt.normalize()


def is_set(values):
    """True where a flag or timestamp column holds a real value (not blank, 'false', '0' or 'no')."""
    text = values.astype("string").str.strip().str.lower().fillna("")
    return ~text.isin(NOT_SET_WORDS)


def has_any_tag(tags, wanted_tags):
    """True where a comma-separated tag list contains any wanted tag (whole tags, case-insensitive)."""
    if not wanted_tags:
        return pd.Series(False, index=tags.index)
    escaped_tags = [re.escape(str(tag).strip().lower()) for tag in wanted_tags]
    whole_tag_pattern = r"(?:^|,)\s*(?:" + "|".join(escaped_tags) + r")\s*(?:,|$)"
    tag_text = tags.astype("string").str.lower().fillna("")
    return tag_text.str.contains(whole_tag_pattern, regex=True)


def contains_any(values, wanted_texts):
    """True where a text column contains any of the wanted texts (case-insensitive)."""
    if not wanted_texts:
        return pd.Series(False, index=values.index)
    escaped_texts = [re.escape(str(text).strip().lower()) for text in wanted_texts]
    value_text = values.astype("string").str.lower().fillna("")
    return value_text.str.contains("|".join(escaped_texts), regex=True)


def normalize_label(values):
    """Make labels comparable: text, trimmed, lowercase."""
    return values.astype("string").str.strip().str.lower()
