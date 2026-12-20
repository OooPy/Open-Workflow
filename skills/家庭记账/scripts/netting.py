"""Reconcile local payment exports without sending transaction data anywhere."""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile

ZERO = Decimal("0.00")

CENT = Decimal("0.01")

CLOSED = {"交易关闭", "支付失败", "交易失败", "还款失败", "已撤销"}

FULL_REFUND = {"已全额退款", "对方已退还"}

SETTLED = {"交易成功", "支付成功", "对方已收钱", "已转账", "已支付"}

WECHAT_REFUND = re.compile(
    "已退款\\s*[（(]\\s*[¥￥]?\\s*([\\d,]+(?:\\.\\d{1,2})?)\\s*[)）]"
)


def _money(value):
    try:
        amount = Decimal(str(value).strip().replace(",", ""))
        if not amount.is_finite() or amount < 0 or amount != amount.quantize(CENT):
            return None
        return amount.quantize(CENT)
    except (InvalidOperation, ValueError):
        return None


def _mark(row, state, reason):
    row.update(state=state, reason=reason)


def _is_alipay_receipt(row):
    return row["platform"] == "alipay" and (
        row["status"] == "退款成功" or row.get("category_raw") == "退款"
    )


def _is_wechat_receipt(row):
    return (
        row["platform"] == "wechat"
        and row["direction"] != "支出"
        and (
            "退款" in row.get("category_raw", "")
            or "退款" in row["status"]
            or row.get("refund_original_id")
        )
    )


def _alipay_parents(row, originals):
    account = (row["platform"], row["owner"])
    order = row["order_id"]
    prefixes = [order[: m.start()] for m in re.finditer("[_*]", order) if m.start()]
    candidates = {
        (*account, part) for part in prefixes if (*account, part) in originals
    }
    if not candidates and prefixes:
        candidates.add((*account, prefixes[0]))
    if row["refund_original_id"] not in {"", "/"}:
        candidates.add((*account, row["refund_original_id"]))
    return candidates


def _prepare(bills):
    rows = []
    groups = defaultdict(list)
    for bill in bills:
        row = dict(bill)
        for col in (
            "platform",
            "owner",
            "order_id",
            "merchant_order_id",
            "refund_original_id",
            "status",
            "direction",
            "pay_method",
            "counterparty",
            "time",
            "category_raw",
            "item",
            "remark",
        ):
            row[col] = str(row.get(col) or "").strip()
        key = (row["platform"], row["owner"], row["order_id"])
        amount = _money(row.get("amount"))
        row.update(
            key=":".join(key),
            gross=amount if amount is not None else ZERO,
            refund=ZERO,
            net=ZERO,
            state="",
            reason="",
            original_key="",
        )
        rows.append(row)
        if key[0] not in {"alipay", "wechat"} or not key[1] or key[2] in {"", "/"}:
            _mark(row, "待核对", "缺少有效平台、使用者或交易单号")
        else:
            groups[key].append(row)
        if amount is None:
            _mark(row, "待核对", "金额无效")
    return (rows, groups)


def _deduplicate(groups):
    active = {}
    conflicted = set()
    for key, versions in groups.items():
        fields = (
            "gross",
            "status",
            "direction",
            "time",
            "category_raw",
            "pay_method",
            "counterparty",
            "item",
            "merchant_order_id",
            "refund_original_id",
            "remark",
        )
        unique = {}
        for row in versions:
            signature = (row.get("account_id"), *(row[f] for f in fields))
            if signature in unique and (not row["state"]):
                _mark(row, "重复", "同一来源流水重复导出")
            else:
                unique[signature] = row
        if len(unique) > 1 or any(r["state"] == "待核对" for r in versions):
            conflicted.add(key)
            for row in versions:
                if row["state"] != "重复":
                    _mark(row, "待核对", "同一流水内容冲突或金额无效")
        else:
            active[key] = next(iter(unique.values()))
            active[key]["reference_only"] = all(
                r.get("reference_only") for r in versions
            )
    return (active, conflicted)


def _collect_refunds(rows, active, conflicted):
    originals = {
        key
        for key, row in active.items()
        if key[0] == "alipay" and (not _is_alipay_receipt(row))
    }
    known = originals | conflicted
    refund_groups = defaultdict(list)
    uncertain_refunds = set()
    for row in rows:
        if not _is_alipay_receipt(row) or row["state"] == "重复":
            continue
        candidates = _alipay_parents(row, known)
        parent = next(iter(candidates)) if len(candidates) == 1 else None
        if parent:
            row["original_key"] = ":".join(parent)
        if row["state"] or row["status"] != "退款成功" or len(candidates) > 1:
            uncertain_refunds.update(candidates)
            _mark(row, "待核对", "退款状态、金额或原单键有冲突")
        elif parent in originals:
            refund_groups[parent].append(row)
            _mark(row, "排除", "退款凭证已归原付款")
        else:
            row["refund_orphan"] = parent not in conflicted
            _mark(row, "待核对", "退款原单缺失或有冲突，需跨期核对")
    return (refund_groups, uncertain_refunds)


def _merchant(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\\s\u3000]+", "", text)
    text = re.sub("(?:[-—－_]+退款|\\(退款\\))$", "", text)
    if text in {"", "/", "微信支付", "微信", "财付通", "商户消费", "转账", "微信红包"}:
        return ""
    return text.casefold()


def _wechat_parent_index(payments):
    by_id = defaultdict(list)
    for row in payments:
        by_id[row["owner"], row["order_id"]].append(row)
        merchant_id = row["merchant_order_id"]
        if "红包" in row["category_raw"] and merchant_id not in {
            "",
            "/",
            row["order_id"],
        }:
            by_id[row["owner"], merchant_id].append(row)
    return by_id


def _settle_linked_wechat(receipts, payments, by_id, conflicted):
    linked = defaultdict(list)
    unlinked = []
    for row in receipts:
        ref = row["refund_original_id"]
        if ref in {"", "/"}:
            unlinked.append(row)
            continue
        parents = by_id.get((row["owner"], ref), ())
        if len(parents) != 1:
            row["original_key"] = f"wechat:{row['owner']}:{ref}"
            row["refund_orphan"] = (
                not parents and ("wechat", row["owner"], ref) not in conflicted
            )
            _mark(row, "待核对", "微信退款原单不在本批或原单键有冲突")
            for original in parents:
                _hold_payment(original, "微信退款键对应多笔原付款")
            continue
        parent = parents[0]
        row["original_key"] = parent["key"]
        linked[parent["key"]].append(row)
    covered = {}
    for parent in payments:
        attached = linked.get(parent["key"], ())
        if not attached:
            continue
        total = sum((r["gross"] for r in attached), ZERO)
        covered[parent["key"]] = total
        if parent["refund"] is None or total > parent["refund"]:
            _hold_payment(parent, "微信关联退款超过原付款状态累计，需核实净额")
            for row in attached:
                _mark(row, "待核对", "微信退款凭证已关联，但原付款状态累计不足")
        else:
            for row in attached:
                _mark(row, "排除", "微信退款凭证已按原单键核对，以原付款累计退款入账")
    return (unlinked, covered)


def _hold_payment(payment, reason):
    if payment["net"] > ZERO or payment["reason"] == "全额退款":
        _mark(payment, "待核对", reason)
        payment["net"] = ZERO


def _wechat_group(row, by_merchant):
    party = _merchant(row["counterparty"])
    label = row["category_raw"]
    alias = _merchant(label) if re.search("[-—－_]+退款$", label) else ""
    names = {name for name in (party, alias) if name}
    hits = [
        (row["owner"], name)
        for name in sorted(names)
        if (row["owner"], name) in by_merchant
    ]
    return hits or [(row["owner"], party or alias)]


def _hold_unbalanced(receipts, payments):
    for receipt in receipts:
        _mark(receipt, "待核对", "微信退款无原单键，商户退款合计未对平；核对跨期原单")
        receipt["refund_orphan"] = True
        for pay in payments:
            if pay["time"] <= receipt["time"] and pay["gross"] >= receipt["gross"]:
                receipt["refund_orphan"] = False
                _hold_payment(pay, "同商户后续退款未对平，本笔可能需冲减")


def _wechat_totals_match(payments, receipts, covered):
    movements = [
        (p["time"], 0, max(ZERO, (p["refund"] or ZERO) - covered.get(p["key"], ZERO)))
        for p in payments
    ]
    movements.extend((r["time"], 1, -r["gross"]) for r in receipts)
    balance = ZERO
    for _, _, change in sorted(movements):
        balance += change
        if balance < ZERO:
            return False
    return bool(payments) and balance == ZERO


def _hold_wechat_conflicts(rows, by_id, by_merchant):
    for row in rows:
        if row["state"] != "待核对" or not _is_wechat_receipt(row):
            continue
        ref = row["refund_original_id"]
        if ref not in {"", "/"}:
            parents = by_id.get((row["owner"], ref), ())
            row["original_key"] = f"wechat:{row['owner']}:{ref}"
            for parent in parents:
                _hold_payment(parent, "微信关联退款凭证有冲突")
        else:
            for group in _wechat_group(row, by_merchant):
                _hold_unbalanced([row], by_merchant.get(group, ()))
        row["refund_orphan"] = False
        _mark(row, "待核对", "微信退款凭证冲突，需核实原付款")


def _check_wechat_receipts(rows, active, conflicted):
    payments = [
        r
        for r in active.values()
        if r["platform"] == "wechat" and r["direction"] == "支出"
    ]
    receipts = [r for r in active.values() if _is_wechat_receipt(r)]
    by_id = _wechat_parent_index(payments)
    by_merchant = defaultdict(list)
    for row in payments:
        party = _merchant(row["counterparty"])
        if party:
            by_merchant[row["owner"], party].append(row)
    _hold_wechat_conflicts(rows, by_id, by_merchant)
    unlinked, covered = _settle_linked_wechat(receipts, payments, by_id, conflicted)
    groups = defaultdict(list)
    for row in unlinked:
        possible = _wechat_group(row, by_merchant)
        if len(possible) == 1:
            groups[possible[0]].append(row)
        else:
            _hold_unbalanced([row], [p for key in possible for p in by_merchant[key]])
    for group, evidence in groups.items():
        originals = by_merchant.get(group, ())
        if _wechat_totals_match(originals, evidence, covered):
            for row in evidence:
                _mark(row, "排除", "微信独立退款：同账户商户退款总额与原付款状态一致")
        else:
            _hold_unbalanced(evidence, originals)


BASIC = {
    "time": "交易时间",
    "direction": "收/支",
    "counterparty": "交易对方",
    "refund_original_id": "退款原单号",
    "remark": "备注",
}
COLUMNS = {
    "alipay": dict(
        BASIC,
        amount="金额",
        category_raw="交易分类",
        status="交易状态",
        order_id="交易订单号",
        merchant_order_id="商家订单号",
        item="商品说明",
        pay_method="收/付款方式",
    ),
    "wechat": dict(
        BASIC,
        amount="金额(元)",
        category_raw="交易类型",
        status="当前状态",
        order_id="交易单号",
        merchant_order_id="商户单号",
        item="商品",
        pay_method="支付方式",
    ),
}
REQUIRED = (
    "time",
    "direction",
    "counterparty",
    "amount",
    "category_raw",
    "status",
    "order_id",
)


def read_table(path):
    if path.suffix.lower() == ".csv":
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = path.read_text(encoding="gb18030")
        import io

        return list(csv.reader(io.StringIO(text, newline="")))
    if path.suffix.lower() != ".xlsx":
        raise ValueError
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        sheet = book.worksheets[0]
        data = []
        for row in sheet.iter_rows():
            if any(cell.data_type in {"e", "f"} for cell in row):
                raise ValueError
            data.append([cell.value for cell in row])
        return data
    finally:
        book.close()


def load_bill(owner, platform, path, source):
    if not owner.strip() or platform not in COLUMNS:
        raise ValueError
    fields = COLUMNS[platform]
    table = read_table(path)
    idx = None
    result = []
    for pos, cells in enumerate(table, 1):
        names = [str(c or "").strip() for c in cells]
        if all(fields[k] in names for k in REQUIRED):
            if idx is not None or any(
                names.count(field) > 1 for field in fields.values()
            ):
                raise ValueError
            idx = {k: names.index(v) for k, v in fields.items() if v in names}
            continue
        if idx is None or all(c is None or not str(c).strip() for c in cells):
            continue
        row = {k: cells[i] if i < len(cells) else None for k, i in idx.items()}
        for key in ("order_id", "merchant_order_id", "refund_original_id"):
            if row.get(key) is not None and not isinstance(row[key], str):
                raise ValueError
        if row.get("time") is not None:
            row["time"] = datetime.fromisoformat(
                str(row["time"]).strip().replace("/", "-")
            ).isoformat()
        else:
            raise ValueError
        row["amount"] = str(row["amount"]).strip().lstrip("¥￥").strip()
        row.update(platform=platform, owner=owner.strip(), source=source, line=pos)
        result.append(row)
    if not result:
        raise ValueError
    return result


def settle(key, row, refunds, conflicts):
    if row["state"]:
        return
    if _is_wechat_receipt(row):
        _mark(row, "排除", "退款凭证，仅核对原付款")
        return
    gross, status = row["gross"], row["status"]
    refund = sum((r["gross"] for r in refunds), ZERO)
    partial = WECHAT_REFUND.fullmatch(status) if key[0] == "wechat" else None
    if status in FULL_REFUND:
        if refunds and refund != gross:
            _mark(row, "待核对", "全额退款与凭证不符")
            return
        refund = gross
    elif partial:
        refund = _money(partial.group(1))
    row["refund"] = refund
    if key in conflicts or refund is None or refund > gross:
        _mark(row, "待核对", "退款凭证冲突或超过原付款")
    elif row["direction"] == "收入" or status in CLOSED:
        _mark(row, "排除", "收入、失败或撤销")
    elif (
        row["direction"] != "支出"
        or status not in SETTLED | FULL_REFUND
        and not partial
    ):
        _mark(row, "待核对", "交易方向或状态未确认")
    elif refund == gross:
        _mark(row, "排除", "全额退款" if gross else "零金额")
    elif any(
        word in row["category_raw"] + row["item"] + row["pay_method"]
        for word in ("转账", "红包", "充值", "还款", "亲情卡", "理财", "预付", "储值")
    ):
        _mark(row, "待核对", "需确认实际消费用途")
    else:
        row["net"] = gross - refund
        _mark(row, "候选", "已扣除可核退款")


def summarize(bills):
    rows, groups = _prepare(bills)
    active, conflicts = _deduplicate(groups)
    refunds, uncertain = _collect_refunds(rows, active, conflicts)
    for key, row in active.items():
        settle(key, row, refunds[key], uncertain)
    _check_wechat_receipts(rows, active, conflicts)
    amounts = defaultdict(lambda: ZERO)
    detail = []
    for i, row in enumerate(rows, 1):
        category = row["category_raw"] or "未分类"
        if row["state"] == "候选":
            amounts[category] += row["net"]
        detail.append(
            {
                "文件序号": row.get("source", 1),
                "行号": row.get("line", i),
                "分类": category,
                "状态": row["state"],
                "原因": row["reason"],
                "金额": str(row["gross"])
                if _money(row.get("amount")) is not None
                else None,
                "净支出": str(row["net"]) if row["state"] == "候选" else None,
            }
        )
    counts = Counter(row["state"] for row in rows)
    return {
        "汇总": {
            "净额": str(sum(amounts.values(), ZERO)),
            "笔数": dict(counts),
            "分类": {k: str(v) for k, v in amounts.items()},
        },
        "明细": detail,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--demo", action="store_true")
    src.add_argument(
        "--bill", nargs=3, action="append", metavar=("ACCOUNT", "PLATFORM", "PATH")
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.demo:
            sample = Path(__file__).resolve().parents[1] / "examples/bills.json"
            bills = json.loads(sample.read_text(encoding="utf-8"))
        else:
            bills = []
            for index, (owner, platform, path) in enumerate(args.bill, 1):
                bills.extend(load_bill(owner, platform, Path(path), index))
        report = summarize(bills)
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
        print(json.dumps(report["汇总"], ensure_ascii=False))
    except (OSError, ValueError, KeyError, BadZipFile, csv.Error, InvalidOperation):
        parser.error("请检查文件、列名、交易号文本、时间及输出路径，不会覆盖原文件")


if __name__ == "__main__":
    main()
