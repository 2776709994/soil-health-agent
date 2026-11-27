"""Baidu Qianfan public web search for the soil Agent."""
from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from server.providers import baidu_api_key

ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def search_web(query: str, count: int = 5) -> dict:
    query = query.strip()
    if not query or len(query) > 500 or not 1 <= count <= 10:
        return {"status": "invalid", "message": "请提供 1–500 字的搜索词，结果数为 1–10。"}
    try:
        key = baidu_api_key()
    except Exception:
        return {"status": "unavailable", "message": "无法读取百度凭证，请在 Agent 工作台的设置中重新填写。"}
    if not key:
        return {"status": "unconfigured", "message": "请在 Agent 工作台的设置中填写百度千帆 API Key。"}

    request = Request(
        ENDPOINT,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        data=json.dumps({
            "messages": [{"role": "user", "content": query}],
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [{"type": "web", "top_k": count}],
        }, ensure_ascii=False).encode(),
    )
    try:
        with build_opener(NoRedirect).open(request, timeout=12) as response:
            data = json.loads(response.read(1_000_000))
    except HTTPError as exc:
        message = {
            401: "百度搜索鉴权失败，请检查千帆 API Key。",
            403: "百度搜索权限不足，请检查千帆搜索权限。",
            429: "百度搜索调用过频或额度不足，请稍后再试。",
        }.get(exc.code, f"百度搜索暂不可用（HTTP {exc.code}）。")
        return {"status": "unavailable", "message": message}
    except (URLError, TimeoutError, ValueError, UnicodeError):
        return {"status": "unavailable", "message": "无法读取百度搜索响应，请稍后重试。"}
    if not isinstance(data, dict) or data.get("code") not in (None, 0, "0"):
        return {"status": "unavailable", "message": "百度搜索返回业务错误，请检查千帆权限和额度。"}

    rows = data.get("references") or []
    results = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "")
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in {"https", "http"} or not parsed.hostname:
                continue
        except ValueError:
            continue
        results.append({
            "title": str(row.get("title") or url)[:240], "url": url,
            "website": str(row.get("website") or parsed.hostname)[:120],
            "date": str(row.get("date") or "")[:40],
            "snippet": str(row.get("snippet") or row.get("content") or "")[:800],
        })
        if len(results) >= count:
            break
    return {"status": "ok", "source": "百度搜索", "results": results}
