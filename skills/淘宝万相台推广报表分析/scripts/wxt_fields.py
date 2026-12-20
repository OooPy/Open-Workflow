"""各报表的汇总维度和导出列别名。"""

from typing import NamedTuple

from report_io import DATE

BASE = {
    "stat_date": DATE,
    "impressions": ("展现量", "展现次数"),
    "clicks": ("点击量", "点击次数"),
    "spend": ("花费", "消耗", "花费(元)"),
    "transaction_amount": ("总成交金额", "成交金额", "总成交金额(元)"),
    "transaction_orders": ("总成交笔数", "成交笔数"),
}
PLAN = {"campaign_id": ("计划ID", "推广计划ID")}
SUBJECT = {"subject_id": ("主体ID", "商品ID", "内容ID")}
FIELDS = {
    "daily": {},
    "scene": {"scene_name": ("场景名字", "场景名称")},
    "plan": PLAN,
    "product": {**PLAN, **SUBJECT},
    "crowd": {**PLAN, **SUBJECT, "audience_name": ("人群名字", "人群名称")},
    "content": {**PLAN, **SUBJECT},
    "region": {**PLAN, "city": ("市", "城市")},
}
REGION_META = {
    "province": ("省", "省份"),
    "scene_id": ("场景ID",),
    "campaign_name": ("计划名称", "计划名字"),
    "subject_id": ("主体ID",),
}


class ReportConfig(NamedTuple):
    key_columns: tuple[str, ...]
    key_source_columns: tuple[str, ...]


def configuration(kind):
    keys = {"stat_date": DATE, **FIELDS[kind]}
    return ReportConfig(tuple(keys), tuple(names[0] for names in keys.values()))
