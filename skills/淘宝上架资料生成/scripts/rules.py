"""Template-driven field selection, material mapping and whole-word title fitting."""

import math
import re
from collections import defaultdict

from workbook import HEIGHT, TAB, records, rows

UPPER = "帮面/鞋面材质"
HEEL = "鞋跟/跟底款式"
TOE = "鞋头款式"
LINING = {"内里材质", "鞋面内里材质", "靴筒内里材质"}
MATERIALS = {UPPER, "靴筒面材质", "鞋底材质", "鞋垫材质"} | LINING
ALIASES = {
    HEEL: "跟型",
    "靴款品名": "主款式",
    "鞋帮高度": "鞋帮",
    "款式": "类型",
    "材质工艺": "皮革工艺",
    "适用年龄": "适用人群",
}
CORE = {
    "状态",
    "货号",
    "图片",
    "类目",
    TOE,
    HEEL,
    HEIGHT,
    "淘宝标题",
    "导购标题",
    "上市年份季节",
    "适用季节",
    UPPER,
}


def units(s):
    return sum(1 if ord(ch) < 128 else 2 for ch in s)


def titles(brand, season, cat, toe, height, heel, materials, names, words):
    if not all((brand, season, cat, toe, heel)) or height is None:
        return "", ""
    level = "低跟" if height <= 3 else "中跟" if height < 5 else "高跟"
    cat_text, toe, heel = (re.sub("[（）()]", "", s) for s in (cat, toe, heel))
    base = brand + cat_text + level
    guide = next(s for s in (base + toe + heel, base + toe, base[:15]) if len(s) <= 15)
    material = next(
        (names[v.split("+")[0].strip()] for v in materials[:2] if v.split("+")[0].strip() in names),
        "",
    )
    if (
        not material
        and "革" not in "".join(materials)
        and any(re.search("反绒|猄|牛皮|羊皮|猪皮|真皮|剖层", v) for v in materials)
    ):
        material = "真皮"
    text = brand + material + season + "新款" + guide.removeprefix(brand)
    if units(text) > 60:
        return "", guide
    for _, group, word in words:
        if group in ("*", cat) and word and word not in text and units(text + word) <= 60:
            text += word
    return text, guide


def height_cm(raw):
    text = re.split("[（(]", raw.strip().lower())[0].replace(" ", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(cm|厘米|mm|毫米)?", text)
    if not match:
        return None
    value = float(match[1]) / (10 if match[2] in ("mm", "毫米") else 1)
    if not math.isfinite(value):
        return None
    return int(value) if value.is_integer() else value


def split(raw):
    return [s.strip() for s in raw.split("&&") if s.strip() and not s.startswith("[")]


class Rules:
    def __init__(self, config):
        self.config = config
        path = config["template"]
        self.headers = list(next(rows(path, TAB), {}).values())
        if len(set(self.headers)) != len(self.headers) or not CORE.issubset(self.headers):
            raise ValueError("款式信息表头缺失或重复")
        self.allowed = defaultdict(lambda: defaultdict(dict))
        for d in records(path, "可填属性", ["类目", "属性", "可填写值"]):
            if all(d.get(k) for k in ("类目", "属性", "可填写值")):
                val = d["可填写值"]
                self.allowed[d["类目"]][d["属性"]].setdefault(val.casefold(), val)
        if not self.allowed:
            raise ValueError("类目字典为空")
        self.mapping = {}
        for d in records(path, "属性映射", ["类目", "属性", "源值", "目标值"]):
            if d.get("启用", "是") != "是" or not d.get("目标值"):
                continue
            key = (d.get("类目", ""), d.get("属性", ""), d.get("源值", "").casefold())
            self.mapping.setdefault(key, d["目标值"])
        self.names = {
            d["材质目标值"]: d["标题用词"]
            for d in records(path, "__标题材质", ["材质目标值", "标题用词", "启用"])
            if d.get("启用") == "是" and d.get("材质目标值") and d.get("标题用词")
        }
        self.words = sorted(
            [
                (int(d["优先级"]), d["类目"], d["词"])
                for d in records(path, "标题词库", ["类目", "词", "优先级", "启用"])
                if d.get("启用") == "是" and d.get("词")
            ],
            key=lambda x: x[0],
        )

    def category(self, visual, purchase):
        aliases = self.config.get("category_aliases", {})
        for name in ("淘宝类目", "主款式", "类型", "商品类目", "品类"):
            source = purchase if name == "品类" else visual
            choices = []
            for raw in split(source.get(name, "")):
                cat = aliases.get(raw, raw)
                if cat in self.allowed and cat not in choices:
                    choices.append(cat)
            if choices:
                return choices[0] if len(choices) == 1 else None
        if visual.get("商品类目") == "女单鞋":
            cat = visual.get("开口深度", "") + "单鞋"
            if cat in self.allowed:
                return cat
        return None

    def convert(self, cat, prop, raw, warnings):
        if not raw or raw.startswith("["):
            return None
        options = self.allowed[cat][prop]
        direct = options.get(raw.casefold())
        converted = self.mapping.get(
            (cat, prop, raw.casefold()), self.mapping.get(("*", prop, raw.casefold()), "")
        )
        mapped = options.get(converted.casefold())
        if direct or mapped:
            return (direct or mapped) if cat == "雪地靴" else (mapped or direct)
        if prop not in MATERIALS:
            return None
        candidates = []
        if cat == "玛丽珍鞋" and prop == "内里材质" and re.search("厚绒|毛绒|绒里", raw):
            candidates = ["其他"]
        elif prop in LINING | {"鞋垫材质"} and re.search("厚绒|毛绒", raw):
            candidates = ["人造长毛绒", "人造毛绒"]
        elif prop in (UPPER, "靴筒面材质") and "+" in raw:
            candidates = ["复合材料", "多种材质拼接", "混合材质", "合成材料"]
        elif prop == "鞋底材质" and "+" in raw:
            candidates = ["复合底", "复合材料", "混合材质"]
        elif "织物" in raw:
            candidates = ["布", "织物", "混合材质"]
        elif "革" in raw and cat != "雪地靴":
            candidates = ["合成革", "PU", "合成材料"]
        value = next((options[v.casefold()] for v in candidates if v.casefold() in options), None)
        if value:
            warnings.append(f"{prop}按通用规则由{raw}转为{value}")
        return value

    def build(self, sku, visual, purchase, state):
        cat = self.category(visual, purchase)
        if not cat:
            raise ValueError("无法唯一匹配淘宝类目")
        warnings = []
        fields = self.allowed[cat]
        cfg = self.config
        group = cfg["seasons"].get(cat, cfg["seasons"].get("靴类" if "靴" in cat else "其他", {}))
        brand = cfg["brand"]
        values = {"货号": sku, "类目": cat, "状态": state}
        raw_height = purchase.get("跟高（cm）", "")
        height = height_cm(self.mapping.get(("*", HEIGHT, raw_height.casefold()), raw_height))
        values[HEIGHT] = height
        required = set(fields).intersection(self.headers) | {
            HEIGHT,
            TOE,
            HEEL,
            "淘宝标题",
            "导购标题",
        }
        # The duplicate people column is an auxiliary boot-height field on two categories only.
        required.discard("适用人群2")
        required.discard("图片")
        upper = purchase.get("ERP材质") or purchase.get("网页材质")
        materials = {
            UPPER: upper,
            "靴筒面材质": upper,
            "鞋底材质": purchase.get("鞋底材质"),
            "鞋垫材质": purchase.get("鞋垫材质"),
            **{p: purchase.get("内里材质") for p in LINING},
        }
        defaults = {
            "适用人群": "青年（18-40周岁）",
            "厚薄": "常规",
            "适用场景": "日常",
            **cfg.get("defaults", {}),
            "适用季节": group.get("wear", ""),
            "上市年份季节": group.get("launch", ""),
        }
        if "适用场景" in self.headers and "适用场景" not in required:
            values["适用场景"] = defaults["适用场景"]
        if (
            visual.get("鞋底材质")
            and materials["鞋底材质"]
            and visual["鞋底材质"] != materials["鞋底材质"]
        ):
            warnings.append("鞋底信息不一致，适用时采用采购材质")
        for prop in self.headers:
            if prop not in required or prop in values or prop in ("淘宝标题", "导购标题"):
                continue
            if prop in materials:
                values[prop] = self.convert(cat, prop, materials[prop], warnings)
            elif prop == "鞋跟高度" and cat == "雪地靴":
                values[prop] = height
            else:
                sources = (
                    [defaults[prop]]
                    if prop in defaults
                    else [visual.get(prop, ""), visual.get(ALIASES.get(prop, ""), "")]
                )
                if prop == "靴款品名":
                    sources.append(visual.get("类型", ""))
                for raw in sources:
                    matches = [self.convert(cat, prop, word, warnings) for word in split(raw)]
                    valid = list(dict.fromkeys(v for v in matches if v))
                    if valid:
                        values[prop] = valid[0]
                        if len(valid) > 1:
                            warnings.append(f"{prop}按来源顺序选取{valid[0]}")
                        break
        if cat in ("马丁靴", "切尔西靴") and "适用人群2" in self.headers:
            values["适用人群2"] = visual.get("筒高", "")
        for prop in (TOE, HEEL):
            if prop not in fields:
                values[prop] = visual.get(ALIASES.get(prop, prop), "")
        inputs = [values.get(p) or "" for p in (UPPER, "靴筒面材质", "内里材质")]
        season = group.get("title") or group.get("launch")
        title, guide = titles(
            brand,
            season,
            cat,
            values.get(TOE),
            height,
            values.get(HEEL),
            inputs,
            self.names,
            self.words,
        )
        values.update({"淘宝标题": title, "导购标题": guide})
        pending = [k for k in self.headers if k in required and values.get(k) in (None, "")]
        return {"values": values, "pending": pending, "warnings": warnings}
