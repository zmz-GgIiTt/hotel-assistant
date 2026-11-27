"""Run the demo H5 API flow with an independent cookie jar."""

import argparse
import http.cookiejar
import json
import mimetypes
from pathlib import Path
from secrets import token_hex
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

from assistant.embeddings import NoRedirect
from assistant.media import MAX_IMAGE_BYTES
from backend.app import DEMO_CODE


def run(base_url, image_path=None):
    client = build_opener(ProxyHandler({}), HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect())

    def call(path, data=None, *, form_type=None):
        content_type = form_type or "application/json"
        payload = data if form_type else json.dumps(data).encode() if data is not None else None
        request = Request(base_url + path, payload, {"Content-Type": content_type})
        with client.open(request, timeout=35) as response:
            return json.load(response)

    def check(value, key, expected, step):
        if value.get(key) != expected:
            raise ValueError(f"{step} 返回 {key}={value.get(key)!r}")
        print(f"{step}通过")

    session = "/api/session"
    chat = "/api/assistant/chat"
    public = call(session)
    check(public, "demo", True, "演示环境")
    check(public, "role", "visitor", "游客会话")
    check(call(chat, {"message": "早餐几点开始？"}), "kind", "answer", "公开酒店问答")
    check(call(chat, {"message": "从西安钟楼到西安鼓楼怎么走"}), "kind", "restricted", "游客路线权限")
    check(call(session, {"code": DEMO_CODE}), "role", "guest", "演示客房入住")

    route = {
        "message": "查询步行路线",
        "travel": {
            "kind": "route", "mode": "walking",
            "origin": {"coord_system": "GCJ-02", "coordinates": [108.947029, 34.259479]},
            "destination": {"coord_system": "GCJ-02", "coordinates": [108.942252, 34.256576]},
        },
    }
    result = call(chat, route)
    check(result, "kind", "travel", "住客路线")
    check(result.get("map", {}), "coord_system", "GCJ-02", "地图字段")
    if len(result["map"]["route"]["polyline"]) < 2:
        raise ValueError("路线至少需要两个折线点")

    if image_path is not None:
        with image_path.open("rb") as file:
            image = file.read(MAX_IMAGE_BYTES + 1)
        if not 1 <= len(image) <= MAX_IMAGE_BYTES:
            raise ValueError("样例图片须在 5 MiB 以内")
        boundary = token_hex(16)
        mime = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
        headers = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="example"\r\nContent-Type: {mime}\r\n\r\n'
        form = headers.encode("ascii") + image + f"\r\n--{boundary}--\r\n".encode("ascii")
        attachment = call("/api/assistant/attachments", form, form_type=f"multipart/form-data; boundary={boundary}")
        check(attachment, "mime_type", "image/jpeg", "住客上传")
        result = call(chat, {"message": "根据照片查找地点", "attachment_ids": [attachment["id"]]})
        check(result, "kind", "travel", "图片地点查询")
        if not result.get("places"):
            raise ValueError("图片没有找到地点候选")

    check(call(session, {"code": ""}), "role", "visitor", "退出后转回游客")


def main():
    parser = argparse.ArgumentParser(description="验证演示酒店的 H5 助手接口")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="演示 H5 地址")
    parser.add_argument("--image", type=Path, help="可选，包含明确地标或招牌的演示图片")
    args = parser.parse_args()
    try:
        uri = urlsplit(args.url)
        local = uri.hostname in {"127.0.0.1", "localhost", "::1"}
        if uri.scheme != "https" and not (local and uri.scheme == "http"):
            raise ValueError("除本机地址外，请使用 HTTPS 演示地址")
        if not uri.hostname or uri.username or uri.password or uri.query or uri.fragment or uri.path not in ("", "/"):
            raise ValueError("请提供演示 H5 的站点根地址")
        run(args.url.rstrip("/"), args.image)
    except (ValueError, OSError, URLError, KeyError, TypeError) as error:
        parser.exit(1, f"联调失败。{error}\n")


if __name__ == "__main__":
    main()
