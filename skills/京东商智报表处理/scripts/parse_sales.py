"""商智表头别名映射。"""

import re


def _norm_text(text: str) -> str:
    t = str(text).strip().lower()
    t = t.replace("（", "(").replace("）", ")")
    t = re.sub("\\s+", "", t)
    t = re.sub("[\\-_/]", "", t)
    return t


def _build_rename_map(
    columns: list[str], sales_mapping: dict
) -> tuple[dict, list[str]]:
    norm_to_real = {_norm_text(c): c for c in columns}
    rename_map = {}
    missing_target = []
    for target, aliases in sales_mapping.items():
        picked = None
        candidates = [target] + aliases
        for a in candidates:
            real = norm_to_real.get(_norm_text(a))
            if real:
                picked = real
                break
        if picked:
            rename_map[picked] = target
        else:
            missing_target.append(target)
    return (rename_map, missing_target)
