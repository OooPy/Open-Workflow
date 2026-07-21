# -*- coding: utf-8 -*-
"""parse_drawer_detail 解析器 smoke 测试。

固化抽屉解析逻辑: 旧解析器假设抽屉文本有「促销」独立行作锚点, 实际不存在,
导致活动明细全丢。本测试用脱敏后的简化文本断言新解析器正确提取活动字段。

抽屉文本只保留 parse_drawer_detail 真正依赖的锚点
(活动id: / 优惠力度: / 开始时间: / 结束时间: + 锚点前一行作活动类型),
所有标识/时间/价格/编码均为虚构值, 不含任何真实数据。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 让测试能 import 同目录上层的 scrape_jd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from scrape_jd import parse_drawer_detail  # noqa: E402

# 脱敏后的简化抽屉文本(只保留解析器真正依赖的锚点结构, 值全虚构)
REAL_DRAWER_TEXT = """<示例商品标题>
SKU ID: <示例SKU>
商品编码: <示例编码>
普惠到手价
99.00
单品促销 2099-01-01 00:00
单品促销
活动id：<示例活动id>
优惠力度：一口价99.00
开始时间：2099-01-01 00:00:00
结束时间：2099-12-31 23:59:59"""


def test_parses_activity_id():
    """活动id 以「：」锚点正确提取(旧解析器因找不到「促销」锚点返回空)。"""
    out = parse_drawer_detail(REAL_DRAWER_TEXT)
    assert out.get("activityId") == "<示例活动id>", f"活动id 错误: {out.get('activityId')}"


def test_parses_discount_rule():
    """优惠力度键值行正确切分。"""
    out = parse_drawer_detail(REAL_DRAWER_TEXT)
    assert out.get("discountRule") == "一口价99.00", f"优惠力度错误: {out.get('discountRule')}"


def test_parses_start_end_time():
    """开始/结束时间键值行正确切分。"""
    out = parse_drawer_detail(REAL_DRAWER_TEXT)
    assert out.get("startTime") == "2099-01-01 00:00:00"
    assert out.get("endTime") == "2099-12-31 23:59:59"


def test_parses_activity_type_and_name():
    """活动类型 = 活动id 前一行(「单品促销」); 京东此抽屉活动名同活动类型。"""
    out = parse_drawer_detail(REAL_DRAWER_TEXT)
    assert out.get("activityType") == "单品促销", f"活动类型错误: {out.get('activityType')}"
    assert out.get("activityName") == "单品促销"


def test_parses_activity_update_time():
    """活动id 前两行带时间戳的行解析出活动更新时间。"""
    out = parse_drawer_detail(REAL_DRAWER_TEXT)
    assert out.get("activityUpdateTime") == "2099-01-01 00:00", f"更新时间错误: {out.get('activityUpdateTime')}"


def test_empty_text_returns_empty_dict():
    """无活动信息(没参加活动的商品)返回空 dict 而非异常。"""
    out = parse_drawer_detail("只有商品信息没有活动")
    assert out == {}, f"应为空 dict: {out}"


if __name__ == "__main__":
    # 允许直接 python 跑(无 pytest 时), 用断言 + 打印
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{passed}/{len(tests)} passed")
    sys.exit(0 if passed == len(tests) else 1)
