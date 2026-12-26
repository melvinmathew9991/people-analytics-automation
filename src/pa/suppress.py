"""Small-cell suppression, applied by every output that leaves the warehouse.

The rule: no published output shows a group of fewer than ``MIN_CELL`` people or a count of 1 to ``MIN_CELL`` - 1
people, or lets such a count be worked out from a rate and its base, or from a total and the other groups.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

import pandas as pd

from pa.config import MIN_CELL


def is_small(count: float, min_cell: int = MIN_CELL) -> bool:
    """A count of people too small to publish. Zero may be shown: it describes no one."""
    return bool(1 <= round(count) < min_cell)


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


def _second_blank(v: pd.Series, hidden: pd.Series, groups: Iterable[pd.Index]) -> pd.Series:
    """Where a group has exactly one hidden count, hide its smallest visible one too (all of them when tied)."""
    hidden = hidden.copy()
    for idx in groups:
        shown = v[idx][~hidden[idx] & v[idx].notna()]
        if hidden[idx].sum() == 1 and len(shown):
            hidden[shown.index[shown == shown.min()]] = True
    return hidden


def suppress_counts(df: pd.DataFrame, cols: Iterable[str], within: list[str], min_cell: int = MIN_CELL) -> pd.DataFrame:
    """Blank counts of people from 1 to ``min_cell`` - 1. Zero stays, so a blank always means a hidden count.

    If a ``within`` group (say, the teams of one business unit) is left with exactly one blank, that count could
    be worked out from the group's total, so its smallest visible count is blanked as well. Ties are all
    blanked: picking one would depend on row order, and two releases that picked differently would reveal both.
    """
    out = df.copy()
    groups = list(out.groupby(within, observed=True).groups.values())
    for col in cols:
        v = pd.to_numeric(out[col]).astype("float64")
        out[col] = v.mask(_second_blank(v, v.between(1, min_cell - 1), groups))
    return out


def small_parts(
    df: pd.DataFrame, total: str, parts: Sequence[str], within: Sequence[str], min_cell: int = MIN_CELL
) -> pd.DataFrame:
    """Which counts to hide when ``parts`` add up to at most ``total`` and the rows of a ``within`` group to a published sum.

    Hides counts of 1 to ``min_cell`` - 1, a second count wherever one alone is hidden in a group, and the smallest
    visible part wherever the total less the visible parts would leave 1 to ``min_cell`` - 1 people.
    """
    cols = [total, *parts]
    v = df[cols].astype("float64")
    hidden = v.ge(1) & v.lt(min_cell)
    groups = list(df.groupby(list(within), observed=True).groups.values())
    while True:
        before = int(hidden.to_numpy().sum())
        for c in cols:
            hidden[c] = _second_blank(v[c], hidden[c], groups)
        shown = v[list(parts)].mask(hidden[list(parts)])
        left = v[total] - shown.sum(axis=1)
        exposed = left.between(1, min_cell - 1) & ~hidden[total]
        smallest = shown.where(shown > 0).min(axis=1)
        for c in parts:
            hidden[c] |= exposed & (shown[c] == smallest)
        if int(hidden.to_numpy().sum()) == before:
            return hidden


def small_rates(rate: pd.Series, base: pd.Series, within: Sequence[pd.Series] = (), min_cell: int = MIN_CELL) -> pd.Series:
    """True where ``rate`` x ``base`` gives away 1 to ``min_cell`` - 1 people, on either side of the rate.

    An internal fill rate of 6% on 147 hires is 9 people; an acceptance rate of 95% on 100 offers is 5 refusals.
    With ``within``, a group left with one hidden rate loses a second one, as in ``suppress_counts``.
    """
    count = (pd.to_numeric(rate).astype("float64") * pd.to_numeric(base).astype("float64")).round()
    rest = pd.to_numeric(base).astype("float64").round() - count
    hidden = count.between(1, min_cell - 1) | rest.between(1, min_cell - 1)
    if len(within):
        hidden = _second_blank(count, hidden, list(count.groupby(list(within), observed=True).groups.values()))
    return hidden


def round_base(base: pd.Series, min_cell: int = MIN_CELL) -> pd.Series:
    """The size of a group to the nearest 10, blank below ``min_cell``: enough to judge a rate, not to undo it."""
    b = pd.to_numeric(base).astype("float64")
    return ((b / 10).round() * 10).where(b >= min_cell)


def blank_small(record: Any, min_cell: int = MIN_CELL) -> Any:
    """A nested record of counts with every whole number from 1 to ``min_cell`` - 1 replaced by None."""
    if isinstance(record, dict):
        return {k: blank_small(v, min_cell) for k, v in record.items()}
    return None if isinstance(record, int) and not isinstance(record, bool) and 1 <= record < min_cell else record


def is_safe(df: pd.DataFrame, size_col: str, value_cols: Iterable[str], min_cell: int = MIN_CELL) -> bool:
    """True when no row below the threshold carries a value."""
    small = df[size_col].fillna(0) < min_cell
    return not any(df.loc[small, c].notna().any() for c in value_cols if c in df.columns)
