"""HTTP 打开器：优先直连，连接/握手失败时回退系统代理。

Windows 上 urllib 会读取系统代理（注册表 Internet Settings）。当本机代理工具
无法转发目标域名时，表现是 SSLEOFError 或连接被重置，而 curl 等不读注册表的
客户端却正常。模型与搜索接口多为国内域名，直连即可；海外服务仍可通过回退走
系统代理，因此不牺牲可用性。

超时不重试：代理往往会让请求一直挂到超时，重试只会把等待翻倍。
"""
from __future__ import annotations

import ssl
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_DIRECT = build_opener(ProxyHandler({}), NoRedirect())
_SYSTEM = build_opener(NoRedirect())


def _should_fallback(exc: URLError) -> bool:
    reason: Any = exc.reason
    if isinstance(reason, ssl.SSLError):
        return True
    if isinstance(reason, ConnectionError):
        return True
    if isinstance(reason, TimeoutError):
        return False
    return isinstance(reason, OSError)


def open_url(request, timeout: float = 100):
    """先直连；仅在连接或 TLS 层失败时改用系统代理重试一次。"""
    try:
        return _DIRECT.open(request, timeout=timeout)
    except URLError as exc:
        if not _should_fallback(exc):
            raise
        return _SYSTEM.open(request, timeout=timeout)
