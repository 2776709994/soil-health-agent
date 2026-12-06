from dataclasses import dataclass
from secrets import token_hex

from fastapi import Request
from fastapi.responses import JSONResponse

from engine.demo_scope import current_visitor, valid_visitor


VISITOR_COOKIE = '__Host-soil-visitor'


@dataclass(frozen=True)
class TunnelAccess:
    hostname: str
    https: bool = True

    @property
    def origin(self) -> str:
        return f"{'https' if self.https else 'http'}://{self.hostname}"

    async def dispatch(self, request: Request, call_next):
        rejected = self.check(request)
        if rejected is not None:
            return rejected
        cookie = VISITOR_COOKIE if self.https else 'soil-lan-visitor'
        supplied = request.cookies.get(cookie)
        visitor = supplied if valid_visitor(supplied) else token_hex(24)
        token = current_visitor.set(visitor)
        try:
            response = await call_next(request)
        finally:
            current_visitor.reset(token)
        path = request.scope['path']
        if not path.startswith('/assets/'):
            response.headers['Cache-Control'] = 'no-store'
            if supplied != visitor:
                response.set_cookie(cookie, visitor, secure=self.https, httponly=True, samesite='lax')
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Content-Security-Policy'] = "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        return response

    def check(self, request: Request) -> JSONResponse | None:
        if request.headers.get('host') != self.hostname or (self.https and (not request.client or request.client.host != '127.0.0.1')):
            return JSONResponse({'detail': '请使用正式演示网址。'}, status_code=403)

        path = request.scope['path']
        method = request.method
        read_only = method in {'GET', 'HEAD'}
        is_api = path.startswith('/api/')
        if is_api:
            origin = request.headers.get('origin')
            if (origin and origin != self.origin) or request.headers.get('sec-fetch-site') == 'cross-site':
                return JSONResponse({'detail': '请直接打开正式演示网址。'}, status_code=403)

        settings = ('/api/providers', '/api/search/baidu')
        if not read_only and any(path == base or path.startswith(base + '/') for base in settings):
            return JSONResponse({'detail': '请在本机工作台修改模型和搜索设置。'}, status_code=403)

        request.state.public_demo = True
        if read_only and (path in {'/', '/index.html', '/agent.html', '/soil-brand.png', '/favicon.ico'} or path.startswith('/assets/')):
            return None
        if path == '/api/chat':
            return JSONResponse({'detail': '请使用工作台内的对话入口。'}, status_code=404)
        if is_api and method in {'POST', 'PUT', 'PATCH'}:
            length = request.headers.get('content-length', '')
            limit = 512_000 if path == '/api/agent/sessions' else 64 * 1024
            if not length.isascii() or not length.isdecimal() or len(length) > 6 or int(length) > limit:
                return JSONResponse({'detail': '演示输入超过大小限制。'}, status_code=413)
        if is_api:
            return None
        return JSONResponse({'detail': '未找到页面。'}, status_code=404)
