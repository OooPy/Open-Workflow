"""Turn product facts and shooting briefs into repeatable three-image story cards."""

import argparse
import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Styling:
    occasion: str
    color_palette: str


@dataclass(frozen=True)
class GroupContext:
    image_persona_key: str
    outfit: Styling
    scene: str


def require(valid, why):
    if not valid:
        raise ValueError(why)


def normalize_text(value):
    require(
        isinstance(value, str) and value.strip() and "|" not in value,
        "字段应为非空文本且不含竖线",
    )
    return " ".join(value.split())


def stable_seed(*parts: object) -> int:
    raw = "|".join(str(part or "") for part in parts)
    return int(hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16], 16)


def sample_unique(
    rng: random.Random, items: list[dict[str, Any]], used: set[str]
) -> str:
    candidates = [
        normalize_text(item.get("prompt_en"))
        for item in items
        if normalize_text(item.get("prompt_en"))
    ]
    rng.shuffle(candidates)
    for candidate in candidates:
        if candidate not in used:
            used.add(candidate)
            return candidate
    candidate = candidates[0]
    used.add(candidate)
    return candidate


def select_texture_roles(
    config: dict[str, Any], seed: str, sku: str, sequence: int
) -> list[dict[str, Any]]:
    texture = config["product_texture_display"]
    roles_by_key = {role["key"]: role for role in texture["roles"]}
    patterns = texture.get("role_patterns") or [
        [role["key"] for role in texture["roles"][:3]]
    ]
    offset = stable_seed(seed, sku, "texture-role-offset") % len(patterns)
    pattern = patterns[(offset + sequence - 1) % len(patterns)]
    missing = [key for key in pattern if key not in roles_by_key]
    if missing:
        raise SystemExit(
            f"配置 product_texture_display.role_patterns 引用了未知角色: {missing}"
        )
    return [roles_by_key[key] for key in pattern]


def build_dedupe_key(
    sku: str, group_context: GroupContext, camera_angle_set: str
) -> str:
    return "|".join(  # noqa: FLY002 - 拒绝隐式转换空值或非文本字段
        [
            sku,
            group_context.image_persona_key,
            group_context.outfit.occasion,
            group_context.outfit.color_palette,
            group_context.scene,
            camera_angle_set,
        ]
    )


def labels(values, minimum=1):
    require(
        isinstance(values, list) and len(values) >= minimum, f"至少需要 {minimum} 项"
    )
    result = [normalize_text(v) for v in values]
    require(len(set(result)) == len(result), "同一列表中存在重复内容")
    return result


def role_config(data):
    roles = data.get("roles")
    require(isinstance(roles, dict) and len(roles) >= 3, "请提供至少三种画面角色")
    items = [
        {"key": normalize_text(k), "action": normalize_text(v)}
        for k, v in roles.items()
    ]
    names = {r["key"] for r in items}
    require(len(names) == len(items), "角色名称重复")
    patterns = data.get("patterns")
    require(isinstance(patterns, list) and patterns, "请给出画面角色顺序")
    checked = [labels(row, 3) for row in patterns]
    require(
        all(len(row) == 3 and set(row) <= names for row in checked),
        "每组恰好使用三个已定义的不同角色",
    )
    return {"product_texture_display": {"roles": items, "role_patterns": checked}}


def context(row):
    require(isinstance(row, dict), "场景简报须为对象")
    return GroupContext(
        normalize_text(row.get("audience")),
        Styling(
            normalize_text(row.get("occasion")), normalize_text(row.get("palette"))
        ),
        normalize_text(row.get("scene")),
    )


def plan(data, history=None):
    require(isinstance(data, dict), "输入应为对象")
    sku = normalize_text(data.get("sku"))
    product = normalize_text(data.get("product"))
    attributes = labels(data.get("facts"))
    seed = normalize_text(data.get("seed", "edition"))
    angles = [{"prompt_en": name} for name in labels(data.get("angles"), 3)]
    config = role_config(data)
    briefs = data.get("briefs")
    require(isinstance(briefs, list) and briefs, "请提供场景简报数组")
    known = set()
    if history is not None:
        require(
            isinstance(history, dict) and isinstance(history.get("keys"), list),
            "历史文件缺少 keys 数组",
        )
        for k in history["keys"]:
            require(isinstance(k, str) and k and k.count("|") == 5, "历史键格式无效")
            known.add(k)
    groups = []
    skipped = []
    contexts = {}
    for index, brief in enumerate(briefs, 1):
        ctx = context(brief)
        seq = contexts.setdefault(ctx, len(contexts) + 1)
        roles = select_texture_roles(config, seed, sku, seq)
        style = ctx.outfit
        rng = random.Random(
            stable_seed(
                seed,
                sku,
                ctx.image_persona_key,
                style.occasion,
                style.color_palette,
                ctx.scene,
            )
        )
        used = set()
        shots = []
        for i, role in enumerate(roles):
            angle = sample_unique(rng, angles, used)
            fact = attributes[(seq - 1 + i) % len(attributes)]
            shots.append(
                {
                    "role": role["key"],
                    "angle": angle,
                    "fact": fact,
                    "direction": f"{ctx.scene}，{style.color_palette}。{angle}，{role['action']}。核实并呈现{fact}。",
                }
            )
        signature = json.dumps(
            [s["angle"] for s in shots], ensure_ascii=False, separators=(",", ":")
        )
        key = build_dedupe_key(sku, ctx, signature)
        if key in known:
            skipped.append(index)
            continue
        known.add(key)
        copy = f"{style.occasion}的{product}。画面设在{ctx.scene}，重点看{'、'.join(dict.fromkeys(s['fact'] for s in shots))}。"
        groups.append(
            {
                "brief": index,
                "sku": sku,
                "audience": ctx.image_persona_key,
                "caption": copy,
                "shots": shots,
                "key": key,
            }
        )
    return {"groups": groups, "skipped_briefs": skipped, "keys": sorted(known)}


def emit(report, output):
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if output is not None:
        with output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--history", type=Path, help="读取上次生成的清单")
    parser.add_argument("--out", type=Path, help="保存至新的 JSON")
    args = parser.parse_args()
    try:
        data = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        history = None
        if args.history is not None:
            history = json.loads(args.history.read_text(encoding="utf-8-sig"))
            require(isinstance(history, dict), "历史清单须为对象")
        emit(plan(data, history), args.out)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
