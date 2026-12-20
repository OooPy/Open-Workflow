"""按本地资料要求检查一款商品，按需与独立整理的快照逐项比较。"""

import argparse
import json
from pathlib import Path


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError(f"JSON 内有同名字段 {name}，请先消除歧义")
        fields[name] = value
    return fields


def read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    if not isinstance(data, dict):
        raise TypeError("文件顶层应是 JSON 对象")
    return data


def text(value, where):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{where} 需填写非空文本，首尾不能有空格")
    return value


def labels(values, where):
    if not isinstance(values, list):
        raise TypeError(f"{where} 应为列表")
    for value in values:
        text(value, where)
    if len(set(values)) != len(values):
        raise ValueError(f"{where} 含重复项")
    return values


def attributes(values, required, where):
    if not isinstance(values, dict):
        raise TypeError(f"{where} 应为对象")
    for name in required:
        if name not in values:
            raise ValueError(f"{where} 缺少 {name}")
    for name, value in values.items():
        text(name, where)
        text(value, f"{where} 的 {name}")
    return values


def inspect_item(product, rules):
    if not isinstance(product, dict) or not isinstance(rules, dict):
        raise TypeError("请分别提供商品和要求对象")
    required = labels(rules.get("必填属性"), "必填属性")
    axes = labels(rules.get("规格维度"), "规格维度")
    checked = {field: text(product.get(field), field) for field in ("款号", "标题", "类目")}
    checked["属性"] = attributes(product.get("属性"), required, "商品属性")
    images = labels(product.get("图片标记"), "图片标记")
    if not images:
        raise ValueError("至少填写一个图片标记，第一张为主图")
    checked["图片标记"] = images

    rows = product.get("SKU")
    if not isinstance(rows, list) or not rows:
        raise ValueError("至少填写一个 SKU")
    variants = {}
    combinations = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise TypeError(f"SKU 第 {index} 行应是对象")
        code = text(row.get("编码"), f"SKU 第 {index} 行编码")
        if code in variants:
            raise ValueError(f"SKU 编码重复 {code}")
        choices = attributes(row.get("规格"), axes, f"{code} 规格")
        if set(choices) != set(axes):
            raise ValueError(f"{code} 出现未登记的规格维度")
        combination = tuple(choices[axis] for axis in axes)
        if combination in combinations:
            raise ValueError(f"{code} 规格组合重复")
        combinations.add(combination)
        values = {"规格": choices}
        for field, minimum in (("单价分", 1), ("库存", 0)):
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ValueError(f"{code} 的 {field} 应为不小于 {minimum} 的整数")
            values[field] = value
        variants[code] = values
    checked["SKU"] = variants
    return checked


def differences(expected, observed, prefix=""):
    for field in sorted(expected.keys() | observed.keys()):
        path = f"{prefix}/{field}" if prefix else field
        if field not in observed:
            yield f"快照缺少 {path}"
        elif field not in expected:
            yield f"快照多出 {path}"
        elif isinstance(expected[field], dict):
            yield from differences(expected[field], observed[field], path)
        elif expected[field] != observed[field]:
            yield f"内容不一致 {path}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="含要求和商品的 UTF-8 JSON 资料")
    parser.add_argument("--snapshot", type=Path, help="独立快照 JSON，顶层为商品对象")
    args = parser.parse_args()
    try:
        plan = read(args.plan)
        rules = plan.get("要求")
        expected = inspect_item(plan.get("商品"), rules)
        print(f"本地预检通过，款号 {expected['款号']}，共 {len(expected['SKU'])} 个 SKU。")
        if args.snapshot:
            observed = inspect_item(read(args.snapshot), rules)
            changes = list(differences(expected, observed))
            if changes:
                parser.exit(1, "\n".join(changes) + "\n")
            print("两份资料的检查字段一致。")
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
