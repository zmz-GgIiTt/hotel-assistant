"""Travel tools and short-lived, per-session continuation of POI selections."""

import json
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import ToolNode, ToolRuntime
from pydantic import BaseModel, ConfigDict

from assistant.planner import mode_for
from backend.store import digest, now


SCHEMA = """
CREATE TABLE IF NOT EXISTS assistant_choices (
    session_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE,
    payload TEXT NOT NULL, expires_at INTEGER NOT NULL
);
"""


class ToolInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    fields: dict


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    kind: str
    message: str


def travel_tool(assistant, kind):
    def call(fields: dict, runtime: ToolRuntime[Any, Any]):
        context = runtime.context
        result = assistant.travel_answer(kind, fields, context.token, context.stay is not None)
        return ToolResult.model_validate(result).model_dump()

    return StructuredTool.from_function(
        call, name=kind, description=f"查询本地旅行信息 {kind}，仅返回实际工具结果。",
    )


def choices(reply, params=None):
    places = reply.get("places") or []
    points = [{"coord_system": "GCJ-02", "coordinates": p["coordinates"]}
              if p.get("coordinates") else {"place_id": p["id"]} for p in places]
    return {"points": points, "names": [p["name"] for p in places], "request": reply.get("travel_request") or params or {"kind": "route"},
            "field": reply.get("select_field", "destination")}


class TravelAgent:
    def __init__(self, assistant):
        self.store = assistant.store
        self.provider = assistant.travel
        self.node = ToolNode([travel_tool(assistant, name) for name in
                              ("places", "weather", "traffic", "route", "crowd")], handle_tool_errors=False)
        with self.store.connection() as db:
            db.executescript(SCHEMA)

    @staticmethod
    def load(db, token):
        row = db.execute("SELECT payload FROM assistant_choices WHERE session_hash=? AND expires_at>?",
                         (digest(token), now())).fetchone()
        return json.loads(row[0]) if row else None

    def remember(self, token, value):
        with self.store.connection(write=True) as db:
            self.store.current_stay(db, token, required=True)
            db.execute("DELETE FROM assistant_choices WHERE expires_at<=? OR session_hash=?", (now(), digest(token)))
            if value:
                db.execute("INSERT INTO assistant_choices VALUES (?,?,?)",
                           (digest(token), json.dumps(value), now()+600))

    async def run(self, task, context, upstream, config):
        kind, fields = task.kind, dict(task.params)
        choice = fields.pop("choice", None)
        selected = None
        if context.stay is not None and kind == "route":
            saved = context.choices
            if upstream is not None:
                if upstream["kind"] != "travel" or not upstream.get("places"):
                    return {"kind": "clarify", "message": "地点还未确定，暂时无法计算路程。"}
                saved = choices(upstream, {"kind": "route", **fields})
            if choice is not None or (not fields.get("destination") and saved):
                if not saved or not saved["points"]:
                    return {"kind": "clarify", "message": "没有可选的地点，请重新搜索。"}
                points = saved["points"]
                if choice is None and len(points) == 1:
                    choice = 1
                original = dict(saved["request"])
                if mode := mode_for(task.text):
                    original["mode"] = mode
                if not choice or not 1 <= choice <= len(points):
                    return {"kind": "clarify", "message": f"请回复第几个地点（1 至 {len(points)}）。",
                            "select_field": saved["field"], "travel_request": original}
                fields = original
                kind = fields.pop("kind")
                fields[saved["field"]] = points[choice-1]
                if kind == "route" and saved["field"] == "destination":
                    selected = saved["names"][choice-1]
        for key in ("origin", "near"):
            if isinstance(fields.get(key), str) and fields[key] in ("酒店", "本酒店", "这里", "宾馆"):
                fields[key] = self.provider.origin
        args = ToolInput(fields=fields).model_dump()
        message = AIMessage(content="", tool_calls=[{"name": kind, "args": args, "id": "trip"}])
        result = await self.node.ainvoke({"messages": [message]}, config=config)
        reply = json.loads(result["messages"][0].content)
        if selected and reply.get("map", {}).get("route"):
            for marker in reply["map"].get("markers", []):
                if marker["id"] == "end":
                    marker["label"] = selected
            reply["message"] = reply["message"].replace("到终点，", f"到{selected}，", 1)
            reply["travel"]["summary"] = reply["message"]
        return reply
