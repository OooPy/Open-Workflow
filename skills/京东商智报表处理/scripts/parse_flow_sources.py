"""层级流量只保留叶节点。"""

import pandas as pd

CHANNEL_COLUMNS = ["channel_1", "channel_2", "channel_3", "channel_4"]


def _to_text(value):
    if pd.isna(value):
        return None
    s = str(value).strip()
    return s if s and s not in {"-", "--", "—"} else None


def _has_channel_value(value):
    return _to_text(value) is not None


def _channel_depth(row: pd.Series) -> int:
    depth = 0
    for index, column in enumerate(CHANNEL_COLUMNS, start=1):
        if _has_channel_value(row.get(column)):
            depth = index
    return depth


def _is_descendant(parent: pd.Series, child: pd.Series) -> bool:
    parent_depth = _channel_depth(parent)
    child_depth = _channel_depth(child)
    if parent_depth == 0 or child_depth <= parent_depth:
        return False
    for column in CHANNEL_COLUMNS[:parent_depth]:
        if parent.get(column) != child.get(column):
            return False
    return True


def _fill_leaf_path(row: pd.Series) -> pd.Series:
    last_value = None
    for column in CHANNEL_COLUMNS:
        current_value = _to_text(row.get(column))
        if current_value is not None:
            row[column] = current_value
            last_value = current_value
            continue
        if last_value is not None:
            row[column] = last_value
    return row


def _normalize_hierarchy(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    leaf_indexes = []
    rows = list(df.itertuples(index=True, name="FlowRow"))
    for index, row in enumerate(rows):
        parent = pd.Series(row._asdict())
        parent_date = parent["date"]
        has_child = False
        for next_row in rows[index + 1 :]:
            child = pd.Series(next_row._asdict())
            if child["date"] != parent_date:
                continue
            if _is_descendant(parent, child):
                has_child = True
                break
        if not has_child:
            leaf_indexes.append(parent["Index"])
    leaf_df = df.loc[leaf_indexes].copy()
    leaf_df = leaf_df.apply(_fill_leaf_path, axis=1)
    return leaf_df
