"""Small-cell suppression, applied in one place by every output that leaves the warehouse.

A group smaller than ``MIN_CELL`` people is reported as suppressed rather than shown, so no
dashboard, report, API response or export can be used to single out an individual.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from pa.config import MIN_CELL


def suppress(df: pd.DataFrame, size_col: str, value_cols: Iterable[str], min_cell: int = MIN_CELL) -> pd.DataFrame:
    """Blank ``value_cols`` where ``size_col`` is below ``min_cell`` and add a ``suppressed`` flag."""
    out = df.copy()
    small = out[size_col].fillna(0) < min_cell
    for col in value_cols:
        if col in out.columns:
            out[col] = out[col].astype("float64" if pd.api.types.is_numeric_dtype(out[col]) else "object")
            out.loc[small, col] = None
    out["suppressed"] = small.to_numpy()
    return out


def suppress_counts(df: pd.DataFrame, cols: Iterable[str], within: list[str], min_cell: int = MIN_CELL) -> pd.DataFrame:
    """Blank counts of people from 1 to ``min_cell`` - 1. Zero stays, so a blank always means a hidden count.

    If a ``within`` group (say, the teams of one business unit) is left with exactly one blank, that count could
    be worked out from the group's total, so its smallest visible count is blanked as well. Ties are all
    blanked: picking one would depend on row order, and two releases that picked differently would reveal both.
    """
    out = df.copy()
    for col in cols:
        v = pd.to_numeric(out[col]).astype("float64")
        hidden = v.between(1, min_cell - 1)
        for _, idx in out.groupby(within, observed=True).groups.items():
            shown = v[idx][~hidden[idx] & v[idx].notna()]
            if hidden[idx].sum() == 1 and len(shown):
                hidden[shown.index[shown == shown.min()]] = True
        out[col] = v.mask(hidden)
    return out


def is_safe(df: pd.DataFrame, size_col: str, value_cols: Iterable[str], min_cell: int = MIN_CELL) -> bool:
    """True when no row below the threshold carries a value."""
    small = df[size_col].fillna(0) < min_cell
    return not any(df.loc[small, c].notna().any() for c in value_cols if c in df.columns)
