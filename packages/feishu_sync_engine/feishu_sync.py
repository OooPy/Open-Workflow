"""飞书多维表格（Bitable）双向同步 — 通用 CRUD（纯能力，零业务依赖）。

封装飞书 OpenAPI 的 tenant_access_token 获取与多维表格记录增删改查。
``FeishuClient`` 凭证由构造参数显式传入（app_id/app_secret/base_url/token_ttl），
不从任何隐式配置读取，调用方负责注入。

外部写审批为可注入的 ``write_guard`` 回调（与 feishu_sheet 同款），默认不拦。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import requests

_TENANT_TOKEN_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
BASE_RECORD_BATCH_MAX = 200

# 可注入的写审批回调（与 feishu_sheet.set_write_guard 共用同一治理闸）。
_WRITE_GUARD: Callable[..., None] | None = None


def set_write_guard(guard: Callable[..., None] | None) -> None:
    """注入外部写审批回调（由业务侧 adapter 在启动时调用）。"""
    global _WRITE_GUARD
    _WRITE_GUARD = guard


def _check_write(provider: str, target: str, action: str) -> None:
    if _WRITE_GUARD is not None:
        _WRITE_GUARD(provider=provider, target=target, action=action)


@dataclass(frozen=True, slots=True)
class FeishuCredentials:
    """飞书凭证的最小通用结构（业务侧的 FeishuConfig 因字段兼容可直接传入）。"""

    app_id: str = ""
    app_secret: str = ""
    base_url: str = "https://open.feishu.cn/open-apis"
    token_ttl: int = 7000


def _base_record_batch_size(batch_size: int) -> int:
    if batch_size < 1:
        raise ValueError("飞书多维表格批量记录数必须大于 0")
    if batch_size > BASE_RECORD_BATCH_MAX:
        raise ValueError(f"飞书多维表格单次批量记录数不能超过 {BASE_RECORD_BATCH_MAX}")
    return batch_size


def get_tenant_access_token(
    app_id: str = "",
    app_secret: str = "",
    *,
    base_url: str = "https://open.feishu.cn/open-apis",
    token_ttl: int = 7000,
    timeout: int = 10,
) -> str:
    if not app_id or not app_secret:
        raise RuntimeError("飞书 get_tenant_access_token 缺少 app_id/app_secret")

    now = time.time()
    cache_key = (base_url, app_id)
    cached = _TENANT_TOKEN_CACHE.get(cache_key)
    if cached and cached.get("token") and now < cached.get("expires", 0):
        return str(cached["token"])

    res = requests.post(
        f"{base_url}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=timeout,
    ).json()
    if "tenant_access_token" not in res:
        raise RuntimeError(f"飞书认证失败: {res}")
    token = str(res["tenant_access_token"])
    expires_in = int(res.get("expire") or token_ttl)
    _TENANT_TOKEN_CACHE[cache_key] = {"token": token, "expires": now + min(token_ttl, expires_in)}
    return token


def feishu_auth_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }


def feishu_get_json(
    url: str,
    token: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    data = requests.get(
        url, headers=feishu_auth_headers(token), params=params, timeout=timeout
    ).json()
    if data.get("code", 0) != 0:
        raise RuntimeError(f"飞书 API GET 错误: {data}")
    return data


def feishu_post_json(
    url: str,
    token: str,
    body: dict[str, Any],
    *,
    timeout: int = 30,
) -> dict[str, Any]:
    _check_write("feishu_api", url, "post_json")
    data = requests.post(url, headers=feishu_auth_headers(token), json=body, timeout=timeout).json()
    if data.get("code", 0) != 0:
        raise RuntimeError(f"飞书 API POST 错误: {data}")
    return data


class FeishuClient:
    """飞书 OpenAPI 客户端（通用）。凭证由构造参数显式传入，不读电商配置。"""

    def __init__(
        self,
        config: Any | None = None,
        *,
        app_id: str = "",
        app_secret: str = "",
        base_url: str = "https://open.feishu.cn/open-apis",
        token_ttl: int = 7000,
    ):
        if config is not None:
            # 业务侧的 FeishuConfig 或本层的 FeishuCredentials（duck typing）。
            self._app_id = getattr(config, "app_id", "") or app_id
            self._app_secret = getattr(config, "app_secret", "") or app_secret
            self._base_url = getattr(config, "base_url", "") or base_url
            self._token_ttl = getattr(config, "token_ttl", 0) or token_ttl
        else:
            self._app_id = app_id
            self._app_secret = app_secret
            self._base_url = base_url
            self._token_ttl = token_ttl

    def _get_token(self) -> str:
        return get_tenant_access_token(
            self._app_id,
            self._app_secret,
            base_url=self._base_url,
            token_ttl=self._token_ttl,
        )

    def _headers(self) -> dict:
        return feishu_auth_headers(self._get_token())

    def _get(self, url: str, **kwargs) -> dict:
        kwargs.setdefault("timeout", 30)
        res = requests.get(url, headers=self._headers(), **kwargs)
        data = res.json()
        if data.get("code", 0) != 0:
            raise RuntimeError(f"飞书 API GET 错误: {data}")
        return data

    def _post(self, url: str, **kwargs) -> dict:
        _check_write("feishu_api", url, "post")
        kwargs.setdefault("timeout", 30)
        res = requests.post(url, headers=self._headers(), **kwargs)
        data = res.json()
        if data.get("code", 0) != 0:
            raise RuntimeError(f"飞书 API POST 错误: {data}")
        return data

    # ─── 通用表操作（app_token/table_id 由调用方作为参数传入） ───

    def list_records(
        self,
        app_token: str,
        table_id: str,
        fields: list[str] | None = None,
        filter_expr: str | None = None,
        page_size: int = 500,
    ) -> list[dict]:
        url = f"{self._base_url}/bitable/v1/apps/{app_token}/tables/{table_id}/records"
        all_items: list[dict] = []
        page_token = None
        while True:
            params: dict[str, Any] = {"page_size": page_size}
            if page_token:
                params["page_token"] = page_token
            if fields:
                params["field_names"] = json.dumps(fields)
            if filter_expr:
                params["filter"] = filter_expr
            data = self._get(url, params=params)
            items = data.get("data", {}).get("items") or []
            all_items.extend(items)
            if not data.get("data", {}).get("has_more"):
                break
            page_token = data["data"]["page_token"]
        return all_items

    def batch_update(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
        batch_size: int = BASE_RECORD_BATCH_MAX,
    ) -> int:
        batch_size = _base_record_batch_size(batch_size)
        url = f"{self._base_url}/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_update"
        total = 0
        for i in range(0, len(records), batch_size):
            chunk = records[i : i + batch_size]
            self._post(url, json={"records": chunk})
            total += len(chunk)
            if i + batch_size < len(records):
                time.sleep(1)
        return total

    def batch_create(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
        batch_size: int = BASE_RECORD_BATCH_MAX,
    ) -> int:
        batch_size = _base_record_batch_size(batch_size)
        url = f"{self._base_url}/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create"
        total = 0
        for i in range(0, len(records), batch_size):
            chunk = records[i : i + batch_size]
            self._post(url, json={"records": chunk})
            total += len(chunk)
            if i + batch_size < len(records):
                time.sleep(1)
        return total

    def delete_records(
        self,
        app_token: str,
        table_id: str,
        record_ids: list[str],
        batch_size: int = BASE_RECORD_BATCH_MAX,
    ) -> int:
        batch_size = _base_record_batch_size(batch_size)
        url = f"{self._base_url}/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_delete"
        total = 0
        for i in range(0, len(record_ids), batch_size):
            chunk = record_ids[i : i + batch_size]
            self._post(url, json={"records": chunk})
            total += len(chunk)
            if i + batch_size < len(record_ids):
                time.sleep(1)
        return total


def _normalize_field(name: str) -> str:
    return re.sub(r"\s+", "", name).replace("（", "(").replace("）", ")")


class FeishuSync:
    """飞书多维表格双向同步（通用）。app_token/table_id 由调用方传入。"""

    def __init__(self, client: FeishuClient | None = None):
        self._client = client or FeishuClient()

    def pull_products(self, app_token: str, table_id: str) -> dict[str, dict]:
        records = self._client.list_records(app_token, table_id)
        products: dict[str, dict] = {}
        for r in records:
            fields = {_normalize_field(k): v for k, v in r["fields"].items()}
            erp = str(fields.get("ERP货号", "")).strip()
            if not erp:
                continue
            fields["_record_id"] = r["record_id"]
            products[erp] = fields
        return products

    def push_product_updates(
        self,
        app_token: str,
        table_id: str,
        updates: dict[str, dict],
        products: dict[str, dict] | None = None,
    ) -> int:
        if products is None:
            products = self.pull_products(app_token, table_id)
        batch = []
        for erp_code, field_updates in updates.items():
            product = products.get(erp_code)
            if not product:
                continue
            batch.append(
                {
                    "record_id": product["_record_id"],
                    "fields": field_updates,
                }
            )
        if not batch:
            return 0
        return self._client.batch_update(app_token, table_id, batch)

    def pull_table(
        self,
        app_token: str,
        table_id: str,
        key_field: str,
        fields: list[str] | None = None,
    ) -> dict[str, dict]:
        records = self._client.list_records(app_token, table_id, fields=fields)
        result: dict[str, dict] = {}
        for r in records:
            raw_fields = {_normalize_field(k): v for k, v in r["fields"].items()}
            key = str(raw_fields.get(key_field, "")).strip()
            if not key:
                continue
            raw_fields["_record_id"] = r["record_id"]
            result[key] = raw_fields
        return result
