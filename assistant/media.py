
"""Parse, normalize and store short-lived guest attachments."""

import re
import secrets
import sqlite3
from contextlib import contextmanager
from io import BytesIO
from threading import Event, Thread

from PIL import Image, ImageOps, UnidentifiedImageError
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header

from backend.store import Problem, digest, now


MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_FORM_BYTES = MAX_IMAGE_BYTES + 16_384
MAX_PIXELS = 24_000_000
MAX_EDGE = 1536
MIME_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
ATTACHMENT_ID = re.compile(r"[A-Za-z0-9_-]{24}")
ATTACHMENT_TTL = 15 * 60
MAX_ACTIVE = 8
MAX_PER_MESSAGE = 3


def read_image_form(content_type, size, read):
    media_type, params = parse_options_header(content_type)
    boundary = params.get(b"boundary", b"")
    if media_type != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        raise Problem(415, "请通过 multipart/form-data 上传图片")
    if not 1 <= size <= MAX_FORM_BYTES:
        raise Problem(413, "单张图片大小上限为 5 MiB")

    payload, headers = bytearray(), {}
    field, value = bytearray(), bytearray()
    complete = False
    parts = 0

    def begin_part():
        nonlocal parts
        parts += 1
        if parts > 1:
            raise Problem(400, "一次只可上传一张图片")

    def collect_field(data, start, end):
        field.extend(data[start:end])

    def collect_value(data, start, end):
        value.extend(data[start:end])

    def finish_header():
        key = bytes(field).lower()
        if key in headers:
            raise Problem(400, "上传请求头重复")
        headers[key] = bytes(value)
        field.clear()
        value.clear()

    def validate_part():
        disposition, options = parse_options_header(headers.get(b"content-disposition", b""))
        if disposition != b"form-data" or options.get(b"name") != b"file" or not options.get(b"filename"):
            raise Problem(400, "请在 file 字段上传图片")
        if b"content-transfer-encoding" in headers:
            raise Problem(400, "请上传原始图片文件")

    def append_image(data, start, end):
        if len(payload) + end - start > MAX_IMAGE_BYTES:
            raise Problem(413, "单张图片大小上限为 5 MiB")
        payload.extend(data[start:end])

    def finish_form():
        nonlocal complete
        complete = True

    parser = MultipartParser(boundary, {
        "on_part_begin": begin_part, "on_header_field": collect_field, "on_header_value": collect_value,
        "on_header_end": finish_header, "on_headers_finished": validate_part,
        "on_part_data": append_image, "on_end": finish_form,
    }, max_size=MAX_FORM_BYTES, max_header_count=8, max_header_size=4096)
    try:
        remaining = size
        while remaining:
            block = read(min(remaining, 65_536))
            if not block:
                raise Problem(400, "图片上传中断，请重试")
            parser.write(block)
            remaining -= len(block)
        parser.finalize()
    except (MultipartParseError, ValueError, UnicodeError, TimeoutError):
        raise Problem(400, "图片上传格式不完整，请重试") from None
    if not complete or parts != 1 or not payload:
        raise Problem(400, "请上传一张完整图片")
    declared = parse_options_header(headers.get(b"content-type", b""))[0].lower().decode("ascii", "replace")
    return normalize_image(payload, declared)


def normalize_image(payload, declared_type):
    try:
        with Image.open(BytesIO(payload), formats=tuple(MIME_TYPES)) as image:
            if declared_type not in ("", "application/octet-stream", MIME_TYPES[image.format]):
                raise Problem(415, "图片类型与文件内容不匹配")
            if image.width * image.height > MAX_PIXELS:
                raise Problem(413, "图片像素过多，请缩小后上传")
            if getattr(image, "n_frames", 1) != 1:
                raise Problem(415, "请上传一张静态图片")
            image.verify()
        with Image.open(BytesIO(payload), formats=tuple(MIME_TYPES)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((MAX_EDGE, MAX_EDGE))
            normalized = image.convert("RGB")
            normalized.info.clear()
            output = BytesIO()
            normalized.save(output, format="JPEG", quality=88)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem(415, "请上传有效的 JPEG、PNG 或 WebP 图片") from None


class AttachmentStore:
    def __init__(self, store):
        self.store = store
        self.directory = store.path.with_suffix(store.path.suffix + ".attachments")
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS assistant_attachments (
                    id TEXT PRIMARY KEY, session_hash TEXT NOT NULL,
                    stay_id INTEGER NOT NULL REFERENCES stays(id), expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS assistant_attachments_expiry ON assistant_attachments(expires_at);
            """)

    def require_session(self, token):
        with self.store.connection() as db:
            self.store.current_stay(db, token, required=True)

    def save(self, token, image):
        self.cleanup()
        attachment_id = secrets.token_urlsafe(18)
        path = self.directory / (attachment_id + ".jpg")
        created = False
        try:
            with self.store.connection(write=True) as db:
                stay = self.store.current_stay(db, token, required=True)
                active = db.execute(
                    "SELECT count(*) FROM assistant_attachments WHERE stay_id = ? AND expires_at > ?",
                    (stay["id"], now()),
                ).fetchone()[0]
                if active >= MAX_ACTIVE:
                    raise Problem(429, "当前入住的暂存图片已达上限，请稍后再上传")
                expires = min(stay["expires_at"], now() + ATTACHMENT_TTL)
                self.directory.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as file:
                    created = True
                    file.write(image)
                db.execute("INSERT INTO assistant_attachments VALUES (?, ?, ?, ?)",
                           (attachment_id, digest(token), stay["id"], expires))
        except Exception:
            if created:
                path.unlink(missing_ok=True)
            raise
        return {"id": attachment_id, "mime_type": "image/jpeg", "expires_at": expires}

    def resolve(self, token, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_PER_MESSAGE:
            raise Problem(400, f"每条消息可引用 1 至 {MAX_PER_MESSAGE} 张图片")
        if any(not isinstance(value, str) or not ATTACHMENT_ID.fullmatch(value) for value in ids):
            raise Problem(400, "图片附件 ID 格式有误")
        with self.store.connection() as db:
            stay = self.store.current_stay(db, token, required=True)
            images = []
            for attachment_id in dict.fromkeys(ids):
                exists = db.execute("""
                    SELECT 1 FROM assistant_attachments
                    WHERE id = ? AND session_hash = ? AND stay_id = ? AND expires_at > ?
                """, (attachment_id, digest(token), stay["id"], now())).fetchone()
                if not exists:
                    raise Problem(404, "图片已过期或不属于当前会话")
                try:
                    images.append((self.directory / (attachment_id + ".jpg")).read_bytes())
                except FileNotFoundError:
                    raise Problem(404, "图片已过期，请重新上传") from None
        return images

    def cleanup(self):
        with self.store.connection(write=True) as db:
            expired = db.execute("""
                SELECT a.id FROM assistant_attachments a LEFT JOIN sessions s ON s.token_hash = a.session_hash
                WHERE a.expires_at <= ? OR s.token_hash IS NULL
            """, (now(),)).fetchall()
            for row in expired:
                attachment_id = row["id"]
                if ATTACHMENT_ID.fullmatch(attachment_id):
                    try:
                        (self.directory / (attachment_id + ".jpg")).unlink(missing_ok=True)
                    except OSError:
                        continue
                db.execute("DELETE FROM assistant_attachments WHERE id = ?", (attachment_id,))

    @contextmanager
    def worker(self):
        stop = Event()

        def run():
            while not stop.is_set():
                try:
                    self.cleanup()
                except sqlite3.OperationalError:
                    pass
                stop.wait(60)

        thread = Thread(target=run, name="attachment-cleanup", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
