from __future__ import annotations

import base64
import ipaddress
import json
import os
import uuid
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr

DATA = Path(__file__).resolve().parent / "data"
REGISTRY = DATA / "providers.json"
SPARK = {
    "id": "spark",
    "name": "讯飞星火",
    "base_url": "https://maas-api.cn-huabei-1.xf-yun.com/v2",
    "model": "spark-x2.6",
}
SPARK_RESPONSES_BASE = SPARK["base_url"].removesuffix("/v2") + "/v1"
SPARK_EFFORT = "low"


def is_spark(provider: dict) -> bool:
    return provider["base_url"] == SPARK["base_url"] and provider["model"].startswith("spark-")


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_LOCK = RLock()
router = APIRouter(prefix="/api/providers")
search_router = APIRouter(prefix="/api/search/baidu")


class ProviderInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=160)
    api_key: SecretStr | None = None
    make_default: bool = False


class ProviderSelection(BaseModel):
    id: str


def _read() -> dict:
    if not REGISTRY.exists():
        return {"active_id": "spark", "providers": [SPARK.copy()]}
    try:
        registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
        entries = registry["providers"]
        if not isinstance(entries, list) or not all(
            isinstance(entry, dict) and all(isinstance(entry.get(field), str) and entry[field]
            for field in ("id", "name", "base_url", "model"))
            and isinstance(entry.get("credential", ""), str)
            for entry in entries
        ) or registry["active_id"] not in {entry["id"] for entry in entries}:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "本机 Provider 配置文件不可读取，请检查配置文件。") from None
    return registry


def _write(registry: dict) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    pending = REGISTRY.with_suffix(".pending")
    pending.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(REGISTRY)


def _protect(key: str) -> str:
    if os.name != "nt":
        raise HTTPException(501, "当前本机密钥存储需要 Windows。")
    import win32crypt

    protected = win32crypt.CryptProtectData(key.encode(), "Soil Agent Provider", None, None, None, 1)
    return base64.b64encode(protected).decode("ascii")


def _unprotect(credential: str) -> str:
    import win32crypt

    _, value = win32crypt.CryptUnprotectData(
        base64.b64decode(credential), None, None, None, 1
    )
    return value.decode()


def _key(provider: dict) -> str:
    if provider.get("credential"):
        return _unprotect(provider["credential"])
    if provider["id"] == "spark":
        return os.environ.get("SPARK_API_KEY", "")
    return ""


def baidu_api_key() -> str:
    with _LOCK:
        credential = _read().get("baidu_search_credential")
    return _unprotect(credential) if credential else os.environ.get("BAIDU_API_KEY", "").strip()


def _public(registry: dict) -> dict:
    fields = ("id", "name", "base_url", "model")
    providers = [
        {**{field: entry[field] for field in fields}, "configured": bool(entry.get("credential") or _key(entry))}
        for entry in registry["providers"]
    ]
    return {"active_id": registry["active_id"], "providers": providers}


def _require_local(request: Request) -> None:
    host = request.headers.get("host", "")
    try:
        parsed_host = urlsplit(f"//{host}").hostname
        origin = request.headers.get("origin")
        same_origin = not origin or urlsplit(origin).netloc.lower() == host.lower()
    except ValueError:
        raise HTTPException(403, "请通过本机地址打开 Provider 设置。") from None
    if not request.client or request.client.host not in LOCAL_HOSTS or parsed_host not in LOCAL_HOSTS or not same_origin:
        raise HTTPException(403, "请通过本机地址打开 Provider 设置。")


def _valid_endpoint(url: str) -> bool:
    try:
        parts = urlsplit(url)
        parts.port
        host = parts.hostname
        if not host or parts.username is not None or parts.password is not None or parts.query or parts.fragment or url.endswith(":"):
            return False
        if "\\" in url or any(ch.isspace() for ch in url):
            return False
        if host in {"localhost", "127.0.0.1", "::1"}:
            return parts.scheme in {"http", "https"}
        if parts.scheme != "https":
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            # Reject alternate numeric IP spellings accepted by some resolvers.
            name = host.rstrip(".")
            return ("." in name and not name.endswith((".local", ".internal", ".localhost"))
                    and any(ch.isalpha() for ch in name) and not name.lower().startswith("0x"))
        return address.is_global and not address.is_multicast
    except ValueError:
        return False


def _provider_values(payload: ProviderInput) -> dict:
    url = payload.base_url.strip().rstrip("/").removesuffix("/chat/completions").rstrip("/")
    name, model = payload.name.strip(), payload.model.strip()
    if not (_valid_endpoint(url) and name and model):
        raise HTTPException(422, "请填写名称、模型 ID 和有效的 OpenAI 兼容 API 地址。远程接口须使用 HTTPS。")
    key = payload.api_key.get_secret_value().strip() if payload.api_key else ""
    if len(key) > 4096 or any(ch.isspace() for ch in key):
        raise HTTPException(422, "API Key 格式无效。")
    result = {"name": name, "base_url": url, "model": model}
    if key:
        result["credential"] = _protect(key)
    return result


def _find(registry: dict, provider_id: str) -> dict:
    for entry in registry["providers"]:
        if entry["id"] == provider_id:
            return entry
    raise HTTPException(404, "找不到此 Provider。")


def active_provider() -> tuple[dict, str]:
    with _LOCK:
        registry = _read()
        provider = _find(registry, registry["active_id"])
        if not _valid_endpoint(provider["base_url"]):
            raise HTTPException(503, "默认 Provider 地址不可用，请在设置中修改。")
        try:
            return provider, _key(provider)
        except (OSError, ValueError, ImportError):
            raise HTTPException(503, "本机无法读取 Provider 凭证，请在设置中重新填写。") from None


def configure_spark(key: str) -> None:
    with _LOCK:
        registry = _read()
        provider = _find(registry, "spark")
        provider.update(SPARK, credential=_protect(key))
        registry["active_id"] = "spark"
        _write(registry)


@router.get("")
def list_providers(request: Request):
    _require_local(request)
    with _LOCK:
        return _public(_read())


@router.post("", status_code=201)
def add_provider(payload: ProviderInput, request: Request):
    _require_local(request)
    values = _provider_values(payload)
    if "credential" not in values:
        raise HTTPException(422, "新增 Provider 时请填写 API Key。")
    entry = {"id": "provider-" + uuid.uuid4().hex, **values}
    with _LOCK:
        registry = _read()
        registry["providers"].append(entry)
        if payload.make_default:
            registry["active_id"] = entry["id"]
        _write(registry)
        return _public(registry)


@router.put("/{provider_id}")
def update_provider(provider_id: str, payload: ProviderInput, request: Request):
    _require_local(request)
    values = _provider_values(payload)
    with _LOCK:
        registry = _read()
        entry = _find(registry, provider_id)
        if entry["base_url"] != values["base_url"] and "credential" not in values:
            raise HTTPException(422, "更换 API 地址时请重新填写该地址的 API Key。")
        entry.update(values)
        _write(registry)
        return _public(registry)


@router.post("/active")
def set_active(payload: ProviderSelection, request: Request):
    _require_local(request)
    with _LOCK:
        registry = _read()
        entry = _find(registry, payload.id)
        if not _key(entry):
            raise HTTPException(422, "请先填写此 Provider 的 API Key。")
        registry["active_id"] = entry["id"]
        _write(registry)
        return _public(registry)


class BaiduCredential(BaseModel):
    api_key: SecretStr


@search_router.get("")
def baidu_status(request: Request):
    _require_local(request)
    with _LOCK:
        return {"configured": bool(_read().get("baidu_search_credential") or os.environ.get("BAIDU_API_KEY", "").strip())}


@search_router.put("")
def configure_baidu(payload: BaiduCredential, request: Request):
    _require_local(request)
    key = payload.api_key.get_secret_value().strip()
    if not key or len(key) > 4096 or any(char.isspace() for char in key):
        raise HTTPException(422, "请填写有效的百度千帆 API Key。")
    with _LOCK:
        registry = _read()
        registry["baidu_search_credential"] = _protect(key)
        _write(registry)
    return {"configured": True}
