"""Run the local hotel guest portal and staff API."""

import argparse
import hmac
import json
import os
import traceback
from contextlib import ExitStack
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from assistant.amap import PHOTO_HOSTS
from assistant.embeddings import EmbeddingError, EmbeddingsClient
from assistant.graph_search import GraphSearch
from assistant.graph_store import DEMO_HOTEL_ID, GraphStore, GraphStoreError
from assistant.media import ATTACHMENT_TTL, MAX_ACTIVE, MAX_IMAGE_BYTES, MAX_PER_MESSAGE, read_image_form
from assistant.service import Assistant
from backend.config import load_local_config
from backend.store import CATALOG, STAGES, TEAMS, Problem, Store, integer, text


ROOT = Path(__file__).resolve().parent.parent
DEMO_CODE = "demo-room-305"
PHOTO_ORIGINS = " ".join(f"https://{host}" for host in PHOTO_HOSTS)
# AMap JS 2.x uses eval-based plugin loading and an inline javascript: probe, so the
# map requires 'unsafe-eval'/'unsafe-inline'. All app output still goes through textContent.
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-eval' 'unsafe-inline' https://*.amap.com; "
    "style-src 'self' 'unsafe-inline' https://*.amap.com; "
    f"img-src 'self' blob: data: https://*.amap.com https://*.autonavi.com http://webapi.amap.com {PHOTO_ORIGINS}; "
    "font-src 'self' data: https://*.amap.com; "
    "connect-src 'self' https://*.amap.com https://*.autonavi.com; "
    "worker-src 'self' blob:; "
    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'"
)
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/admin": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class HotelApp:
    def __init__(self, db_path, admin_key, demo=False, *, graph_search=None):
        self.store = Store(db_path)
        self.assistant = Assistant(self.store, demo, graph_search=graph_search)
        self.admin_key = admin_key
        self.demo = demo
        self.secure_cookie = os.environ.get("HOTEL_SECURE_COOKIE") == "1"
        if demo:
            self.store.seed_demo(DEMO_CODE)


class HotelServer(ThreadingHTTPServer, HotelApp):
    """Embedded server used by existing integrations and the HTTP test suite."""

    def __init__(self, address, db_path, admin_key, demo=False, *, graph_search=None):
        HotelApp.__init__(self, db_path, admin_key, demo, graph_search=graph_search)
        ThreadingHTTPServer.__init__(self, address, Handler)


class Portal:
    def json(self, value, status=200, cookie=None):
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_payload(payload, "application/json; charset=utf-8", status, cookie)

    def body(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            raise Problem(415, "请发送 JSON 请求")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 16_384:
                raise Problem(413, "请求正文大小有误")
            data = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError):
            raise Problem(400, "JSON 格式有误") from None
        if not isinstance(data, dict):
            raise Problem(400, "请求正文须为 JSON 对象")
        return data

    def session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        session = cookies.get("hotel_session")
        return session.value if session else None

    def check_admin(self):
        expected = f"Bearer {self.server.admin_key}".encode()
        provided = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(provided, expected):
            raise Problem(401, "请输入工作台访问密钥")

    def guest(self, path, write):
        store = self.server.store
        token = self.session_token()
        if path == "/api/session" and write:
            code = text(self.body(), "code", 128, optional=True)
            store.close_session(token)
            new_token = store.exchange(code)
            self.json({"role": "guest" if new_token else "visitor"}, cookie=new_token or "")
            return
        if path == "/api/session" and not write:
            with store.connection() as db:
                stay = store.current_stay(db, token)
                value = {"role": "visitor", "demo": self.server.demo}
                if stay is not None:
                    value.update(role="guest", room=stay["room"], stay_id=stay["id"], expires_at=stay["expires_at"])
            self.json(value)
            return
        if path == "/api/catalog" and not write:
            self.json({"services": CATALOG, "stages": STAGES})
            return
        if path == "/api/site" and not write:
            self.json({
                "demo": self.server.demo,
                "city": os.environ.get("HOTEL_CITY", ""),
                "demo_origin": os.environ.get("HOTEL_ORIGIN", "") if self.server.demo else "",
                "amap_js_key": os.environ.get("HOTEL_AMAP_JS_KEY", ""),
                "amap_js_proxy_url": os.environ.get("HOTEL_AMAP_JS_PROXY_URL", ""),
                "upload": {
                    "max_bytes": MAX_IMAGE_BYTES,
                    "max_active": MAX_ACTIVE,
                    "max_per_message": MAX_PER_MESSAGE,
                    "ttl_seconds": ATTACHMENT_TTL,
                },
            })
            return
        if path == "/api/requests":
            data = self.body() if write else None
            with store.connection(write=write) as db:
                stay = store.current_stay(db, token, required=True)
                if write:
                    details = store.validate_request(data)
                    key = text(data, "key", 80)
                    result = store.add_request(db, stay, details, "page", f"page:{key}")
                else:
                    result = store.list_requests(db, stay["id"])
            self.json(result, 201 if write else 200)
            return
        if path == "/api/feedback" and write:
            message = text(self.body(), "content", 600)
            with store.connection(write=True) as db:
                stay = store.current_stay(db, token, required=True)
                receipt = store.add_feedback(db, stay, message)
            self.json(receipt, 201)
            return
        if path == "/api/assistant/attachments" and write:
            media = self.server.assistant.media
            media.require_session(token)
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise Problem(400, "上传正文大小有误") from None
            image = self.read_upload(size)
            self.json(media.save(token, image), 201)
            return
        if path == "/api/assistant/chat" and write:
            self.json(self.server.assistant.chat(self.body(), token))
            return
        if path == "/api/assistant/report" and write:
            self.json(self.server.assistant.report(self.body(), token))
            return
        if path in ("/api/assistant/drafts/confirm", "/api/assistant/drafts/cancel", "/api/assistant/drafts/revise") and write:
            self.json(self.server.assistant.draft_action(path.rsplit("/", 1)[-1], self.body(), token))
            return
        raise Problem(404, "未找到接口")

    def admin(self, path, write):
        store = self.server.store
        assistant = self.server.assistant
        if path == "/api/admin/overview" and not write:
            with store.connection() as db:
                requests = store.list_requests(db)
            self.json({
                "requests": requests, "stays": store.list_stays(),
                "feedback": store.list_feedback(), "teams": TEAMS, "stages": STAGES,
            })
            return
        if path == "/api/admin/stays" and write:
            data = self.body()
            room = text(data, "room", 24)
            reference = text(data, "booking_ref", 80)
            self.json(store.create_stay(room, reference, integer(data, "hours", 1, 720)), 201)
            return
        if path == "/api/admin/stays/end" and write:
            store.end_stay(integer(self.body(), "id", 1, 2**53 - 1))
            self.json({"ok": True})
            return
        if path == "/api/admin/requests/advance" and write:
            data = self.body()
            store.advance_request(
                integer(data, "id", 1, 2**53 - 1),
                integer(data, "stage", 1, len(STAGES) - 1),
                text(data, "team", 20, optional=True),
            )
            self.json({"ok": True})
            return
        if path == "/api/admin/qr" and write:
            value = text(self.body(), "url", 512)
            parsed = urlsplit(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise Problem(400, "请输入完整的扫码链接")
            try:
                import qrcode
                from qrcode.image.svg import SvgPathFillImage
            except ImportError:
                raise Problem(503, "二维码组件还未安装，可先复制扫码链接") from None
            image = qrcode.make(value, image_factory=SvgPathFillImage)
            self.send_payload(image.to_string(), "image/svg+xml")
            return
        if path == "/api/admin/assistant" and not write:
            self.json(assistant.overview())
            return
        if path == "/api/admin/assistant/articles" and write:
            self.json({"id": assistant.update_article(self.body())})
            return
        if path in {"/api/admin/assistant/articles/retry", "/api/admin/assistant/articles/withdraw"} and write:
            assistant.change_publication(self.body(), path.rsplit("/", 1)[-1])
            self.json({"ok": True})
            return
        if path == "/api/admin/assistant/reviews" and write:
            assistant.resolve_review(self.body())
            self.json({"ok": True})
            return
        if path == "/api/admin/assistant/travel-policy" and write:
            assistant.update_policy(self.body())
            self.json(assistant.policy())
            return
        raise Problem(404, "未找到接口")


    def read_upload(self, size):
        return read_image_form(self.headers.get("Content-Type", ""), size, self.rfile.read)


class Handler(Portal, BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Entry credentials and query strings are omitted from server logs.
        pass

    def send_payload(self, payload, content_type, status=200, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        if cookie is not None:
            header = f"hotel_session={cookie}; Path=/; HttpOnly; SameSite=Strict"
            if not cookie:
                header += "; Max-Age=0"
            if self.server.secure_cookie:
                header += "; Secure"
            self.send_header("Set-Cookie", header)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, write):
        try:
            path = urlsplit(self.path).path
            if not write and path in STATIC:
                file_name, content_type = STATIC[path]
                self.send_payload((ROOT / "frontend" / file_name).read_bytes(), content_type)
            elif path.startswith("/api/admin/"):
                self.check_admin()
                self.admin(path, write)
            elif path.startswith("/api/"):
                self.guest(path, write)
            else:
                raise Problem(404, "未找到页面")
        except Problem as error:
            self.json({"error": str(error)}, error.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            traceback.print_exc()
            self.json({"error": "服务器暂时无法处理请求"}, 500)

    def read_upload(self, size):
        timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(15)
            return super().read_upload(size)
        finally:
            self.connection.settimeout(timeout)


def main():
    load_local_config(ROOT / ".env")
    parser = argparse.ArgumentParser(description="酒店助手 H5")
    parser.add_argument("--host", default=os.environ.get("HOTEL_HOST") or "127.0.0.1")
    parser.add_argument("--port", default=os.environ.get("HOTEL_PORT") or 8000, type=int)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--graph-rag", action="store_true", help="使用 Neo4j 演示图谱回答酒店问题")
    args = parser.parse_args()
    if args.graph_rag and not args.demo:
        parser.error("--graph-rag 当前用于演示资料，请同时传入 --demo")
    if not 0 <= args.port <= 65_535:
        parser.error("端口须为 0 至 65535 的整数")
    admin_key = os.environ.get("HOTEL_ADMIN_KEY")
    if not admin_key and args.demo and args.host == "127.0.0.1":
        admin_key = "hotel-demo"
    if not admin_key:
        parser.error("请设置 HOTEL_ADMIN_KEY，或在本机用 --demo 运行")
    db_path = args.db or ROOT / "data" / ("qingdao-demo.sqlite3" if args.demo else "hotel.sqlite3")
    with ExitStack() as stack:
        graph_search = None
        if args.graph_rag:
            try:
                graph = stack.enter_context(GraphStore.from_environment())
            except GraphStoreError as error:
                parser.error(str(error))
            try:
                embeddings = EmbeddingsClient.from_environment()
            except EmbeddingError as error:
                print(f"图谱问答使用全文检索。{error}", flush=True)
                embeddings = None
            graph_search = GraphSearch(graph, embeddings, DEMO_HOTEL_ID)
        import uvicorn
        from backend.asgi import create_app

        server = HotelApp(db_path, admin_key, args.demo, graph_search=graph_search)
        stack.enter_context(server.assistant.publisher.worker())
        stack.enter_context(server.assistant.media.worker())
        uvicorn.run(create_app(server), host=args.host, port=args.port, access_log=False)


if __name__ == "__main__":
    main()
