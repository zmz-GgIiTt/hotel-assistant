"""FastAPI transport sharing the original hotel endpoints and SQLite store."""

import asyncio
from io import BytesIO

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from assistant.media import MAX_FORM_BYTES
from backend.app import CSP, ROOT, STATIC, Portal
from backend.store import Problem


class BufferedPortal(Portal):
    def __init__(self, server, headers, raw):
        self.server = server
        self.headers = headers
        self.rfile = BytesIO(raw)

    def send_payload(self, payload, content_type, status=200, cookie=None):
        self.response = Response(payload, status, headers={"Content-Type": content_type})
        if cookie is not None:
            self.response.set_cookie("hotel_session", cookie, httponly=True, secure=self.server.secure_cookie,
                                     samesite="strict", max_age=None if cookie else 0)

    def handle(self, path, write):
        if path.startswith("/api/admin/"):
            self.check_admin()
            self.admin(path, write)
        else:
            self.guest(path, write)
        return self.response


def create_app(server):
    app = FastAPI(title="青岛酒店住客服务", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return JSONResponse({"error": str(exc)}, exc.status)

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "Content-Security-Policy": CSP,
                                 "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
        return response

    async def portal(request):
        raw = bytearray()
        if request.method == "POST":
            limit = MAX_FORM_BYTES if request.url.path == "/api/assistant/attachments" else 16_384
            try:
                size = int(request.headers.get("content-length", "0"))
                if not 1 <= size <= limit:
                    raise Problem(413, "请求正文大小有误")
                async with asyncio.timeout(15):
                    async for chunk in request.stream():
                        if len(raw) + len(chunk) > size:
                            raise Problem(413, "请求正文大小有误")
                        raw.extend(chunk)
                if len(raw) != size:
                    raise Problem(400, "请求未完整接收")
            except (ValueError, TimeoutError):
                raise Problem(400, "请求正文无效或超时") from None
        return BufferedPortal(server, request.headers, raw)

    @app.post("/api/assistant/chat")
    async def chat(request: Request):
        handler = await portal(request)
        return await server.assistant.workflow.arespond(handler.body(), handler.session_token())

    @app.post("/api/assistant/drafts/{action}")
    async def drafts(action: str, request: Request):
        if action not in {"confirm", "revise", "cancel"}:
            raise Problem(404, "未找到接口")
        handler = await portal(request)
        return await asyncio.to_thread(server.assistant.draft_action, action, handler.body(), handler.session_token())

    @app.api_route("/api/{path:path}", methods=["GET", "POST"])
    async def business(path: str, request: Request):
        handler = await portal(request)
        return await asyncio.to_thread(handler.handle, "/api/" + path, request.method == "POST")

    @app.get("/{path:path}")
    def frontend(path: str):
        entry = STATIC.get("/" + path)
        if entry is None:
            raise Problem(404, "未找到页面")
        filename, mime = entry
        return Response((ROOT / "frontend" / filename).read_bytes(), headers={"Content-Type": mime})

    return app
