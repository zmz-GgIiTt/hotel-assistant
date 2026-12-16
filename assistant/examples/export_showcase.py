"""Export synthetic, allowlisted examples for the public hotel demo. No live integrations."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from assistant.knowledge import DEMO_ARTICLES
from backend.app import DEMO_CODE, HotelApp
from backend.store import CATALOG, STAGES


PROMPTS = [
    "早餐几点开始？推荐附近景点，走过去多久，再送两瓶水",
    "早餐在哪里，几点结束？",
    "推荐附近景点，打车要多久",
    "送两条毛巾和一双拖鞋",
    "我想寄存行李",
    "退房时间是几点",
    "WiFi 怎么连",
]
PLACES = ["五四广场", "青岛奥帆中心", "八大关"]


def export():
    with TemporaryDirectory() as tmp, patch.dict(os.environ, {k: "" for k in os.environ if k.startswith("HOTEL_")}):
        hotel = HotelApp(Path(tmp) / "sample.sqlite3", "sample", demo=True)
        samples = []
        for question in PROMPTS:
            session = hotel.store.exchange(DEMO_CODE)
            places = {"summary": "青岛周边景点演示", "places": [
                {"id": f"sample-{index}", "name": name} for index, name in enumerate(PLACES)]}
            with patch.object(hotel.assistant.travel, "query", return_value=places):
                reply = hotel.assistant.chat({"message": question}, session)
            tasks = []
            for step in reply.get("tasks", [{"result": reply}]):
                result = step["result"]
                intent = step.get("intent") or {"answer": "hotel", "draft": "room"}[result["kind"]]
                task = {"kind": intent}
                if intent == "hotel":
                    task.update(text=result["message"], sources=[r["title"] for r in result["sources"]])
                elif intent == "places":
                    task["names"] = [p["name"] for p in result["places"]]
                elif intent == "route":
                    task.update(after=step["depends_on"], mode=result["travel_request"]["mode"])
                elif intent == "room":
                    task["items"] = {i["service"]: i["quantity"] for i in result["draft"]["items"]}
                else:
                    raise ValueError("Unexpected task type")
                tasks.append(task)
            samples.append({"message": question, "tasks": tasks})
        with hotel.store.connection() as db:
            if hotel.store.list_requests(db):
                raise ValueError("Sample created a ticket without confirmation")
    if [t["kind"] for t in samples[0]["tasks"]] != ["hotel", "places", "route", "room"]:
        raise ValueError("Check composite routing before publishing")
    return {"examples": samples, "catalog": CATALOG, "stages": STAGES, "articles": DEMO_ARTICLES}


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[2] / "showcase"
    folder.mkdir(exist_ok=True)
    data = json.dumps(export(), ensure_ascii=False, indent=2)
    (folder / "samples.js").write_text("const sample = " + data + ";\n", encoding="utf-8", newline="\n")
    print("Wrote showcase/samples.js")
