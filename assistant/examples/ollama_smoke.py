"""Exercise real Ollama routing with a disposable hotel and deterministic travel tools."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from assistant.planner import rules
from backend.app import DEMO_CODE, HotelApp
from backend.config import load_local_config


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    load_local_config(Path(__file__).resolve().parents[2] / ".env")
    check(os.getenv("HOTEL_QWEN_URL") == "http://127.0.0.1:11434/v1/chat/completions"
          and os.getenv("HOTEL_QWEN_MODEL") == "qwen2.5:latest",
          "请核对本机 Ollama 地址和 qwen2.5:latest 配置。")
    print("本机模型", os.environ["HOTEL_QWEN_MODEL"])
    offline = {"HOTEL_DEEPSEEK_URL": "", "HOTEL_LLM_URL": "", "HOTEL_QWEN_KEY": "", "HOTEL_REDIS_URL": ""}
    with patch.dict(os.environ, offline), TemporaryDirectory() as root:
        hotel = HotelApp(Path(root) / "check.sqlite3", "test", demo=True)
        token = hotel.store.exchange(DEMO_CODE)
        assistant = hotel.assistant

        def ask(message):
            # Each probe needs a model decision that the rules alone cannot produce.
            check(rules(message).tasks[0].kind == "hotel", "样例已被规则覆盖，请更换问法")
            start = monotonic()
            result = assistant.chat({"message": message}, token)
            print(f"{monotonic()-start:.1f}s", message, [t["intent"] for t in result.get("tasks", [])] or result["kind"])
            return result

        status = ask("能帮我看看上次叫的东西送到哪了吗")
        check(status["kind"] == "navigate" and status["target"] == "requests", "进度查询未通过模型路由")
        places = {"summary": "测试候选", "places": [{"id": "demo", "name": "示例店", "coordinates": [120.35, 36.06]}]}
        with patch.object(assistant.travel, "query", side_effect=[places, {"summary": "测试路线"}, places]) as query:
            trip = ask("想在五四广场边上找家咖啡店，走过去要多久").get("tasks", [])
            check([t["intent"] for t in trip] == ["places", "route"] and trip[1]["depends_on"] == 0,
                  "地点和路线依赖未通过模型路由")
            check(query.call_count == 2 and query.call_args.kwargs["mode"] == "walking"
                  and query.call_args.args[1]["coordinates"] == places["places"][0]["coordinates"],
                  "步行路线未使用候选坐标")
            mixed = ask("栈桥边上哪儿有海鲜吃，顺便送两瓶水").get("tasks", [])
            check([t["intent"] for t in mixed] == ["places", "room"] and query.call_args.args[1:3] == ("海鲜", "栈桥"),
                  "美食与客房请求未通过模型路由")
            draft = mixed[1]["result"]["draft"]
            check(draft["items"] == [{"service": "water", "quantity": 2}], "草稿数量不符")
        with hotel.store.connection() as db:
            check(not hotel.store.list_requests(db), "确认前不允许建单")
        print("3 项真实模型路由通过，旅行工具使用模拟结果，未创建工单。")


if __name__ == "__main__":
    main()
