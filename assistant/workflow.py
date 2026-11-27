
"""Route a validated assistant request through the hotel tool set."""

from dataclasses import dataclass
from sqlite3 import Row
from typing import Annotated, Any, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator
from typing_extensions import NotRequired, TypedDict

from assistant.agent import Intent, route_intent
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
    intent: NotRequired[Intent]
    reply: NotRequired[dict[str, Any]]


@dataclass(frozen=True)
class ChatContext:
    token: str | None
    stay: Row | None
    images: list[bytes]


class ChatWorkflow:
    def __init__(self, assistant):
        self.assistant = assistant
        branches = {
            "hotel": self.hotel, "travel": self.travel, "image": self.image,
            "navigate": self.navigate, "draft": self.draft,
        }
        graph = StateGraph(ChatState, context_schema=ChatContext)
        graph.add_node("classify", self.classify)
        graph.add_edge(START, "classify")
        for name, node in branches.items():
            graph.add_node(name, node)
            graph.add_edge(name, END)
        graph.add_conditional_edges("classify", lambda state: state["intent"].kind, list(branches))
        self.graph = graph.compile()

    def respond(self, data, token):
        try:
            request = ChatRequest.model_validate(data)
        except ValidationError:
            raise Problem(400, "聊天请求格式有误，请检查文字、附件或旅行查询字段") from None
        with self.assistant.store.connection() as db:
            stay = self.assistant.store.current_stay(db, token)
        images = self.assistant.media.resolve(token, request.attachment_ids) if request.attachment_ids else []
        context = ChatContext(token, stay, images)
        with tracing_context(enabled=False):
            return self.graph.invoke({"request": request}, context=context)["reply"]

    @staticmethod
    def classify(state: ChatState):
        request = state["request"]
        if request.attachment_ids:
            intent = Intent("image")
        elif request.travel is not None:
            intent = Intent("travel", request.travel.kind)
        else:
            intent = route_intent(request.message)
        return {"intent": intent}

    def hotel(self, state: ChatState, runtime: Runtime[ChatContext]):
        context = runtime.context
        return {"reply": self.assistant.hotel_answer(state["request"].message, context.token, context.stay)}

    def travel(self, state: ChatState, runtime: Runtime[ChatContext]):
        request, intent = state["request"], state["intent"]
        context = runtime.context
        fields = request.travel.model_dump() if request.travel else intent.fields
        return {"reply": self.assistant.travel_answer(intent.target, fields, context.token, context.stay is not None)}

    def image(self, state: ChatState, runtime: Runtime[ChatContext]):
        context = runtime.context
        return {"reply": self.assistant.image_answer(state["request"].message, context.token, context.images)}

    def navigate(self, state: ChatState, runtime: Runtime[ChatContext]):
        target = state["intent"].target
        return {"reply": self.assistant.transfer(target, NAVIGATION_MESSAGES[target], runtime.context.stay is not None)}

    def draft(self, state: ChatState, runtime: Runtime[ChatContext]):
        fields, context = state["intent"].fields, runtime.context
        if context.stay is None:
            return {"reply": self.assistant.transfer("request", "", False)}
        if not 1 <= fields["quantity"] <= 10:
            return {"reply": {"kind": "message", "message": "一次可提交 1 至 10 件。请告诉我要申请的数量。"}}
        return {"reply": self.assistant.new_draft(context.token, fields)}
