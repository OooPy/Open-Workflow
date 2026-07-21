# -*- coding: utf-8 -*-
"""把抓取结果写入飞书电子表格「商品ID / 普惠到手价 / 活动名 / 优惠力度 / 起止时间」六列。

写入方式: 整列从第 2 行起覆盖写(A-F 六列)。
真实写入需环境变量 OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED。

配置驱动(不硬编码任何 token/sheet_id):
    所有飞书标识走 ``config/feishu.yaml`` + ``.env`` 环境变量占位。
    见 README.md 第 2 步。

用法:
    python write_feishu.py --in result.json            # dry-run 预览
    python write_feishu.py --in result.json --apply     # 真实写入
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# 把 feishu_sync_engine 包加入 sys.path(仓库根/packages 在 sys.path)
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[2]  # skills/京东到手价查询/scripts → Open Workflow 根
_PACKAGES_DIR = _REPO_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

# 加载 .env(开源版用 python-dotenv, 把环境变量灌进 os.environ)
try:
    from dotenv import load_dotenv

    for _env_path in (_SCRIPT_DIR.parent / "config" / ".env", _REPO_ROOT / ".env"):
        if _env_path.exists():
            load_dotenv(_env_path, override=False)
except ImportError:
    pass  # 没装 dotenv 时假设调用方已自行 export 环境变量

import yaml  # noqa: E402

from feishu_sync_engine import (  # noqa: E402
    FeishuReader,
    resolve_env_ref,
    run_lark_capture,
)

WRITE_CONFIRM_ENV = "OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED"
COL_CODE = "A"        # 商品ID = 商品编码
COL_PRICE = "B"       # 普惠到手价
COL_ACT_NAME = "C"    # 活动名称
COL_DISCOUNT = "D"    # 优惠力度(优惠金额)
COL_START = "E"       # 开始时间
COL_END = "F"         # 结束时间


def _ensure_write_approved() -> None:
    """写前门禁: 要求 OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED。

    这是本脚本唯一的写入闸。feishu_sync_engine 的 ``set_write_guard`` 只在
    ``write_cells``/``set_cell_comments`` 调用链里触发, 本脚本直接用
    ``run_lark_capture`` 调底层 lark-cli, 所以走自己这道闸。
    """
    if os.environ.get(WRITE_CONFIRM_ENV) != "BOSS_CONFIRMED":
        raise SystemExit(
            f"真实写入需先设环境变量 {WRITE_CONFIRM_ENV}=BOSS_CONFIRMED"
        )


def load_feishu_config(config_path: Path) -> dict[str, str]:
    """读取 config/feishu.yaml, 解析 ${VAR} 占位。

    yaml 模板示例(见 config/feishu.example.yaml):
        spreadsheet_token: ${JD_PRICE_SPREADSHEET_TOKEN}
        sheet_id: ${JD_PRICE_SHEET_ID}
    """
    if not config_path.exists():
        raise SystemExit(
            f"配置文件不存在: {config_path}\n"
            f"请复制 config/feishu.example.yaml 为 feishu.yaml 并填入占位。"
        )
    with config_path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return {k: resolve_env_ref(str(v)) for k, v in raw.items()}


def load_records(in_path: Path) -> list[dict]:
    data = json.loads(in_path.read_text(encoding="utf-8"))
    recs = data.get("records") if isinstance(data, dict) else data
    # 过滤掉到手价为空的(没参加活动没到手价的商品)
    return [r for r in recs if r.get("puHuiPrice")]


def build_columns(records: list[dict]) -> tuple[list, list, list, list, list, list]:
    """返回 (codes, prices, actNames, discounts, starts, ends), 按记录顺序对齐。

    活动明细字段从 record["activity"] 取; 没抓到活动的记录该格留空字符串。
    """
    codes, prices, act_names, discounts, starts, ends = [], [], [], [], [], []
    for r in records:
        act = r.get("activity") or {}
        codes.append(r["itemCode"])
        prices.append(r["puHuiPrice"])
        act_names.append(act.get("activityName", "") or "")
        discounts.append(act.get("discountRule", "") or "")
        starts.append(act.get("startTime", "") or "")
        ends.append(act.get("endTime", "") or "")
    return codes, prices, act_names, discounts, starts, ends


def write_range(
    spreadsheet_token: str,
    sheet_id: str,
    col: str,
    values: list,
    batch: int = 200,
) -> None:
    """用 lark-cli sheets +write 写一列(从第 2 行起), 分批避免单次请求过大。

    +write 的 --values 是 2D 数组 [[v,...],...], 直接传值(非 {value:...} 结构),
    维度须与 --range 匹配。这里写单列 N 行 → N x 1 的二维数组。
    飞书单次写入有限制, 每 batch 行一批。
    """
    if not values:
        return
    # 时间列(E/F)用小批量(50行/批), 避免飞书对时间字符串批量写入的限制
    if col in (COL_START, COL_END):
        batch = 50
    total = len(values)
    written = 0
    while written < total:
        chunk = values[written:written + batch]
        start_row = 2 + written  # 从第 2 行起
        end_row = start_row + len(chunk) - 1
        cell_range = f"{col}{start_row}:{col}{end_row}"
        matrix = [[v] for v in chunk]
        args = [
            "sheets", "+write",
            "--as", "user",
            "--spreadsheet-token", spreadsheet_token,
            "--sheet-id", sheet_id,
            "--range", cell_range,
            "--values", json.dumps(matrix, ensure_ascii=False),
        ]
        # run_lark_capture 单步拿 returncode + stdout + stderr, 失败直接抛带完整输出
        result = run_lark_capture(args, timeout=120)
        if result.returncode != 0:
            output = (result.stdout + result.stderr).strip()
            raise RuntimeError(
                f"lark-cli +write 失败 ({cell_range}, exit {result.returncode}): {output[:500]}"
            )
        written += len(chunk)
        print(f"    {col} 列: 已写 {written}/{total} ({cell_range})")


def _write_single_cell(spreadsheet_token: str, sheet_id: str, cell_addr: str, value) -> None:
    """写单个单元格(如表头 A1/C1), 用于补表头行。"""
    args = [
        "sheets", "+write",
        "--as", "user",
        "--spreadsheet-token", spreadsheet_token,
        "--sheet-id", sheet_id,
        "--range", cell_addr,
        "--values", json.dumps([[value]], ensure_ascii=False),
    ]
    result = run_lark_capture(args, timeout=120)
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()
        raise RuntimeError(
            f"lark-cli +write 表头失败 ({cell_addr}, exit {result.returncode}): {output[:300]}"
        )
    print(f"    表头 {cell_addr}: {value}")


def main() -> None:
    ap = argparse.ArgumentParser(description="写入普惠到手价到飞书电子表格")
    ap.add_argument(
        "--in",
        dest="inp",
        default=str(_SCRIPT_DIR.parent / "output" / "result.json"),
    )
    ap.add_argument("--apply", action="store_true", help="真实写入(需 OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED)")
    ap.add_argument(
        "--config",
        default=str(_SCRIPT_DIR.parent / "config" / "feishu.yaml"),
        help="飞书表配置 yaml(默认 config/feishu.yaml)",
    )
    args = ap.parse_args()

    in_path = Path(args.inp)
    if not in_path.exists():
        raise SystemExit(f"输入文件不存在: {in_path}")

    cfg = load_feishu_config(Path(args.config))
    spreadsheet_token = cfg["spreadsheet_token"]
    sheet_id = cfg["sheet_id"]

    records = load_records(in_path)
    print(f"==> 待写入 {len(records)} 条(已过滤无到手价的)")
    print(f"    样本: {records[0]['itemCode']} -> {records[0]['puHuiPrice']}" if records else "    (无数据)")
    if len(records) > 1:
        print(f"          ... {records[-1]['itemCode']} -> {records[-1]['puHuiPrice']}")
    # 活动明细覆盖统计
    with_act = sum(1 for r in records if (r.get("activity") or {}).get("activityId"))
    print(f"    其中 {with_act}/{len(records)} 条有活动明细(C-F 列), 其余 C-F 留空")

    if not args.apply:
        print(f"\n[dry-run] 加 --apply 真实写入; 需先设 {WRITE_CONFIRM_ENV}=BOSS_CONFIRMED")
        return

    # 真写路径: 单闸门禁(环境变量 OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED)
    _ensure_write_approved()

    reader = FeishuReader()
    # 校验读得到表(确认 token/sheet 有效)
    rows = reader.read_sheet_table(
        spreadsheet_token=spreadsheet_token, sheet_id=sheet_id, header_row=1, max_rows=1,
    )
    print(f"==> 表头: {rows[0] if rows else '(空)'}")

    codes, prices, act_names, discounts, starts, ends = build_columns(records)
    last_row = 1 + len(codes)
    print(
        f"==> 覆盖写 A2:A{last_row}(商品ID) B2:B{last_row}(到手价) "
        f"C2:C{last_row}(活动名) D2:D{last_row}(优惠力度) "
        f"E2:E{last_row}(开始) F2:F{last_row}(结束)"
    )
    # 写表头第1行 C-F 列(A/B 已有「商品ID」「普惠到手价」表头, 补 C-F)
    headers = {
        COL_ACT_NAME: "活动名称",
        COL_DISCOUNT: "优惠力度",
        COL_START: "开始时间",
        COL_END: "结束时间",
    }
    for col, title in headers.items():
        _write_single_cell(spreadsheet_token, sheet_id, f"{col}1", title)

    # 写数据行(A-F 列, 从第 2 行起)
    write_range(spreadsheet_token, sheet_id, COL_CODE, codes)
    write_range(spreadsheet_token, sheet_id, COL_PRICE, prices)
    write_range(spreadsheet_token, sheet_id, COL_ACT_NAME, act_names)
    write_range(spreadsheet_token, sheet_id, COL_DISCOUNT, discounts)
    write_range(spreadsheet_token, sheet_id, COL_START, starts)
    write_range(spreadsheet_token, sheet_id, COL_END, ends)
    print(f"\n==> 完成! 已写入 {len(codes)} 行到飞书 sheet {sheet_id}")


if __name__ == "__main__":
    main()
