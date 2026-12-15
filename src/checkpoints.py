"""Checkpoints 1 to 3 from CLAUDE.md: columns present, removed rows logged, merges keep row counts.

Checkpoint 4 (totals and notebook-specific checks before saving) lives in src/validation.py.
"""
import pandas as pd


def require_columns(frame, needed_columns, file_label):
    """Checkpoint 1: stop if a raw file is missing any column listed for it in config.yaml."""
    missing = [column for column in needed_columns if column not in frame.columns]
    if missing:
        raise KeyError(
            f"Checkpoint 1 failed: {file_label} is missing columns {missing}. "
            f"Fix the export, or the column names under 'columns' in config.yaml."
        )


def log_removed_rows(exclusion_log, dataset, reason, removed_rows, net_sales):
    """Checkpoint 2: record how many rows a filter removed and how much net sales went with them."""
    exclusion_log.append(
        {
            "dataset": dataset,
            "reason": reason,
            "rows_removed": len(removed_rows),
            "net_sales_removed": net_sales,
        }
    )


def exclusions_table(exclusion_log, dataset=None):
    """Checkpoint 2: return the logged removals as a table, for one dataset or all of them."""
    table = pd.DataFrame(exclusion_log, columns=["dataset", "reason", "rows_removed", "net_sales_removed"])
    if dataset is not None:
        table = table.loc[table["dataset"] == dataset]
    return table.reset_index(drop=True)


def checked_merge(left, right, merge_name, **merge_arguments):
    """Checkpoint 3: merge two tables and stop if the merge changed the number of rows on the left."""
    rows_before = len(left)
    merged = left.merge(right, **merge_arguments)
    if len(merged) != rows_before:
        raise ValueError(
            f"Checkpoint 3 failed: merge '{merge_name}' changed the row count: {rows_before} -> {len(merged)}."
        )
    return merged
