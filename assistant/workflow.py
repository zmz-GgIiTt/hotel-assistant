
"""Route a validated assistant request through the hotel tool set."""

import asyncio
import operator
import sqlite3
from dataclasses import dataclass
from sqlite3 import Row
from typing import Annotated, Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Send
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator
from typing_extensions import NotRequired, TypedDict

from assistant.planner import Task, plan_message
from assistant.travel_agent import TravelAgent, choices
from backend.store import Problem


NAVIGATION_MESSAGES = {
    "feedback": "可以打开反馈页填写并提交。",
    "requests": "可以打开服务进度查看分配和处理节点。",
    "request": "可以打开服务请求页选择项目。",
}


class TravelRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow")
    kind: Literal["places", "route", "weather", "traffic", "crowd"]

    @field_validator("kind", mode="before")
    @classmethod
    def trim_kind(cls, value):
        return value.strip() if isinstance(value, str) else value


class ChatRequest(BaseModel):
    model_config = ConfigDict(strict=True)
    message: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    attachment_ids: list[str] = Field(default_factory=list, max_length=3)
    travel: TravelRequest | None = None

    @model_validator(mode="after")
    def validate_input(self):
        if not self.message and not self.attachment_ids:
            raise ValueError("需要文字或图片")
        if self.attachment_ids and self.travel is not None:
            raise ValueError("识图和结构化查询分开发送")
        return self


class ChatState(TypedDict):
    request: ChatRequest
    tasks: list[Task]
    replies: Annotated[dict[int, dict], operator.or_]
    reply: NotRequired[dict[str, Any]]


@dataclass(frozen=True, repr=False)
class ChatContext:
    token: str | None
    stay: Row | None
    images: list[bytes]
    draft: tuple[str, int] | None
    choices: dict | None


class ChatWorkflow:
    def __init__(self, assistant):
        self.assistant = assistant
        self.travel = TravelAgent(assistant)
        graph = StateGraph(ChatState, context_schema=ChatContext)
        graph.add_node("plan", self.plan)
        graph.add_node("schedule", lambda state: {})
        graph.add_node("collect", self.collect)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "schedule")
        graph.add_conditional_edges("schedule", self.schedule)
        for branch in ("room", "travel", "hotel", "portal"):
            graph.add_node(branch, self.execute)
            graph.add_edge(branch, "schedule")
        graph.add_edge("collect", END)
        self.graph = graph.compile()

    def respond(self, data, token):
        return asyncio.run(self.arespond(data, token))

    async def arespond(self, data, token):
        try:
            request = ChatRequest.model_validate(data)
        except ValidationError:
            raise Problem(400, "聊天请求格式有误，请检查文字、附件或旅行查询字段") from None
        context = await asyncio.to_thread(self.context, request, token)
        with tracing_context(enabled=False):
            state = await self.graph.ainvoke({"request": request, "replies": {}}, context=context)
        return state["reply"]

    def context(self, request, token):
        with self.assistant.store.connection() as db:
            stay = self.assistant.store.current_stay(db, token)
            row = self.assistant.room.current(db, token, stay) if stay else None
            choices = self.travel.load(db, token) if stay else None
        images = self.assistant.media.resolve(token, request.attachment_ids) if request.attachment_ids else []
        return ChatContext(token, stay, images, (row["id"], row["version"]) if row else None, choices)

    @staticmethod
    def plan(state: ChatState, runtime: Runtime[ChatContext]):
        request = state["request"]
        if request.attachment_ids:
            tasks = [Task(kind="image", text=request.message)]
        elif request.travel is not None:
            tasks = [Task(kind=request.travel.kind, text=request.message,
                          params=request.travel.model_dump(exclude={"kind", "choice"}))]
        else:
            tasks = plan_message(request.message, runtime.context.draft is not None).tasks
        return {"tasks": tasks}

    @staticmethod
    def schedule(state: ChatState):
        ready = []
        for index, task in enumerate(state["tasks"]):
            if index in state["replies"] or (task.after is not None and task.after not in state["replies"]):
                continue
            if task.kind in NAVIGATION_MESSAGES or task.kind == "clarify":
                branch = "portal"
            elif task.kind in ("hotel", "room"):
                branch = task.kind
            else:
                branch = "travel"
            ready.append(Send(branch, {"task": task, "index": index, "multi": len(state["tasks"]) > 1,
                                       "upstream": state["replies"].get(task.after)}))
        return ready or "collect"

    async def execute(self, state, runtime: Runtime[ChatContext], config: RunnableConfig):
        task, context = state["task"], runtime.context
        try:
            if task.kind == "hotel":
                reply = await asyncio.to_thread(self.assistant.hotel_answer, task.text, context.token, context.stay)
            elif task.kind == "room":
                if not context.stay:
                    reply = self.assistant.transfer("request", "", False)
                else:
                    reply = await asyncio.to_thread(self.assistant.room.respond, context.token,
                                                    task.params["phrases"], context.draft)
            elif task.kind == "image":
                reply = await asyncio.to_thread(self.assistant.image_answer, task.text, context.token, context.images)
            elif task.kind == "clarify":
                reply = {"kind": "clarify", "message": task.text}
            elif task.kind in NAVIGATION_MESSAGES:
                reply = self.assistant.transfer(task.kind, NAVIGATION_MESSAGES[task.kind], context.stay is not None)
            else:
                reply = await self.travel.run(task, context, state["upstream"], config)
        except Problem as exc:
            if not state["multi"] or exc.status in (401, 403):
                raise
            reply = {"kind": "error", "message": str(exc)}
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            reply = {"kind": "error", "message": "这项服务暂时无法处理，请稍后重试。"}
        return {"replies": {state["index"]: reply}}

    def collect(self, state: ChatState, runtime: Runtime[ChatContext]):
        results = []
        context = runtime.context
        memory = context.choices
        for index, task in enumerate(state["tasks"]):
            result = state["replies"][index]
            if task.after is not None and result.get("travel_request") and not result.get("places"):
                source = results[task.after]["result"]
                if source.get("places"):
                    source["route_options"] = result["travel_request"]
            if result.get("places"):
                memory = choices(result)
            elif task.kind == "places":
                memory = None
            if task.kind == "route" and result.get("travel_request") and memory and not result.get("places"):
                memory = {**memory, "request": result["travel_request"]}
            if task.kind == "route" and result["kind"] == "travel":
                memory = None
            status = {"clarify": "waiting", "draft": "confirmation", "error": "failed",
                      "unanswered": "unanswered", "restricted": "restricted"}.get(result["kind"], "done")
            if result["kind"] == "message" and task.kind in ("places", "route", "traffic", "weather"):
                status = "failed"
            results.append({"id": index, "intent": task.kind, "depends_on": task.after,
                            "status": status, "result": result})
        if context.stay:
            with self.assistant.store.connection() as db:
                self.assistant.store.current_stay(db, context.token, required=True)
            if memory is not context.choices:
                self.travel.remember(context.token, memory)
        if len(results) == 1:
            return {"reply": results[0]["result"]}
        return {"reply": {"kind": "multi", "tasks": results}}
