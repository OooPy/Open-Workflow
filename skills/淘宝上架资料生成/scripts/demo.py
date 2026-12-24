"""Create a fictional minimal workbook set in a fresh directory."""

import argparse
from pathlib import Path

from workbook import HEIGHT, NS, TAB, cell, column, pack


def sheet(matrix):
    content = []
    for i, row in enumerate(matrix, 1):
        values = "".join(cell(f"{column(j)}{i}", v, 0) for j, v in enumerate(row, 1))
        content.append(f'<row r="{i}">{values}</row>')
    return f'<worksheet xmlns="{NS}"><sheetData>{"".join(content)}</sheetData></worksheet>'


def create(folder):
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "settings.json").write_bytes(
        (Path(__file__).resolve().parents[1] / "settings.example.json").read_bytes()
    )
    vip = folder / "唯品会商品资料"
    vip.mkdir()
    visual = [
        ["款号", "主款式", "鞋头款式", "跟型", "筒高", "闭合方式", "功能"],
        ["DEMO-A", "时装靴", "方头", "粗跟", "短筒", "拉链", "轻便"],
        ["DEMO-B", "时装靴", "圆头", "细跟", "高筒", "拉链", "保暖"],
    ]
    (vip / "商品.xlsx").write_bytes(pack({"商品属性": sheet(visual)}))
    purchase = [
        ["款号", "品类", "ERP材质", "内里材质", "鞋垫材质", "鞋底材质", "跟高（cm）"],
        ["DEMO-A", "短靴", "织物", "短绒", "短绒", "橡胶", "45mm"],
        ["DEMO-B", "长靴", "织物", "短绒", "短绒", "橡胶", "6"],
    ]
    (folder / "采购.xlsx").write_bytes(pack({"总表": sheet(purchase)}))
    fields = [
        "状态",
        "货号",
        "图片",
        "类目",
        "鞋头款式",
        "闭合方式",
        "鞋跟/跟底款式",
        "靴款品名",
        "筒高",
        "帮面/鞋面材质",
        "鞋面内里材质",
        HEIGHT,
        "鞋底材质",
        "鞋垫材质",
        "适用季节",
        "上市年份季节",
        "淘宝标题",
        "导购标题",
    ]
    options = {
        "鞋头款式": ["圆头", "方头"],
        "鞋跟/跟底款式": ["粗跟", "细跟"],
        "筒高": ["高筒", "短筒"],
        "靴款品名": ["时装靴"],
        "帮面/鞋面材质": ["织物"],
        "鞋面内里材质": ["人造短毛绒"],
        "鞋底材质": ["橡胶"],
        "鞋垫材质": ["人造短毛绒"],
        "适用季节": ["冬季"],
        "上市年份季节": ["2025年秋季"],
    }
    choices = [["类目", "属性", "可填写值"]]
    choices.extend(["时装靴", k, v] for k, vs in options.items() for v in vs)
    tabs = {
        TAB: sheet([fields]),
        "可填属性": sheet(choices),
        "属性映射": sheet(
            [
                ["类目", "属性", "源值", "目标值", "启用"],
                ["时装靴", "鞋面内里材质", "短绒", "人造短毛绒", "是"],
                ["*", "鞋垫材质", "短绒", "人造短毛绒", "是"],
            ]
        ),
        "标题词库": sheet(
            [["类目", "词", "优先级", "启用"], ["*", "女鞋", 1, "是"], ["时装靴", "通勤", 2, "是"]]
        ),
        "__标题材质": sheet([["材质目标值", "标题用词", "启用"], ["织物", "织物", "是"]]),
    }
    (folder / "模板.xlsx").write_bytes(pack(tabs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在新目录生成虚构示例资料")
    parser.add_argument("folder", type=Path)
    create(parser.parse_args().folder)
