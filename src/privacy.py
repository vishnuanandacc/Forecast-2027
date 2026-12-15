"""Scramble emails into keys, drop identifying columns, and scan outputs for personal data."""
import hashlib
import re

import pandas as pd


def scramble_emails(frame, key_column, salt):
    """Replace the 'email' column with a salted SHA-256 key of the lowercased, trimmed email.

    Blank emails get an empty key, so customers without an email are never merged into one "customer".
    """
    clean_emails = frame["email"].astype("string").str.strip().str.lower()
    clean_emails = clean_emails.mask(clean_emails == "")
    # hashlib works on one value at a time, so hash each distinct email once (a loop over emails, not rows).
    key_by_email = {
        email: hashlib.sha256((salt + email).encode("utf-8")).hexdigest()
        for email in clean_emails.dropna().unique()
    }
    scrambled = frame.drop(columns=["email"])
    scrambled[key_column] = clean_emails.map(key_by_email).astype("string")
    return scrambled


def drop_identifying_columns(frame, columns_to_drop):
    """Drop identifying columns (such as platform customer ids or company names) that aren't needed."""
    present = [column for column in columns_to_drop if column in frame.columns]
    return frame.drop(columns=present)


def find_personal_data(frame, dataset_name, privacy_settings):
    """Return a list of problems: column names that suggest personal data, or text values with '@' or a phone number."""
    problems = []
    for column in frame.columns:  # a loop over columns, not rows
        if re.search(privacy_settings["forbidden_column_pattern"], column):
            problems.append(f"{dataset_name}.{column}: column name looks like personal data")
        if not (pd.api.types.is_object_dtype(frame[column]) or pd.api.types.is_string_dtype(frame[column])):
            continue
        text = frame[column].astype("string").fillna("")
        rows_with_at = int(text.str.contains("@", regex=False).sum())
        rows_with_phone = int(text.str.contains(privacy_settings["phone_pattern"], regex=True).sum())
        if rows_with_at > 0:
            problems.append(f"{dataset_name}.{column}: {rows_with_at} values contain '@'")
        if rows_with_phone > 0:
            problems.append(f"{dataset_name}.{column}: {rows_with_phone} values look like phone numbers")
    return problems
