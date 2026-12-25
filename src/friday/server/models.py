"""Pydantic request/response models for the OpenAI-compatible API."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, PrivateAttr

from friday.agents.specialists.review import ReviewView

# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class ChatMessage(BaseModel):
    role: str
    content: str = ""
    timestamp_ms: Optional[int] = Field(
        default=None, strict=True, ge=0, le=32503680000000
    )
    name: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None


class ChatCompletionRequest(BaseModel):
    # Only the server can mark its own generated description as transient.
    _retry_system_content: Optional[str] = PrivateAttr(default=None)
    # An alternative to Friday's own system message for standalone requests.
    _compact_capabilities: Optional[str] = PrivateAttr(default=None)
    # Derived locally from shared memory, never accepted from a client.
    _planning_limits: tuple = PrivateAttr(default=())
    _planning_interpreter: bool = PrivateAttr(default=False)
    _prepared_turn: Any = PrivateAttr(default=None)
    _workflow: Any = PrivateAttr(default=None)
    _reply_reviews: Any = PrivateAttr(default=None)
    _offer_plan_preference: bool = PrivateAttr(default=False)
    _allow_verification: bool = PrivateAttr(default=False)
    _public_question: str = PrivateAttr(default="")

    def retry_messages(self) -> List[Dict[str, Any]]:
        # Preserve the fingerprint of clients and saved retries predating timestamps.
        messages = [
            message.model_dump(
                exclude={"timestamp_ms"} if message.timestamp_ms is None else set()
            )
            for message in self.messages
        ]
        if self._retry_system_content is not None:
            messages[0]["content"] = self._retry_system_content
        return messages

    use_personal_memory: bool = True
    allow_planning_model: bool = Field(default=True, strict=True)
    project_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    conversation_only: bool = False
    model: str
    messages: List[ChatMessage]
    temperature: float = 0.7
    max_tokens: int = Field(default=1024, gt=0)
    stream: bool = False
    tools: Optional[List[Dict[str, Any]]] = None
    request_id: Optional[str] = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"
    )
    conversation_id: Optional[str] = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"
    )


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class UsageInfo(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AudioMeta(BaseModel):
    url: str


class ChoiceMessage(BaseModel):
    role: str = "assistant"
    content: Optional[str] = ""
    tool_calls: Optional[List[Dict[str, Any]]] = None
    audio: Optional[AudioMeta] = None


class Choice(BaseModel):
    index: int = 0
    message: ChoiceMessage
    finish_reason: str = "stop"


class ComplexityInfo(BaseModel):
    score: float
    tier: str
    suggested_max_tokens: int


class ToolOutcome(BaseModel):
    tool: str
    status: str
    reused: bool = False


class SpecialistOutcome(BaseModel):
    role: Literal["workload", "portfolio", "research", "planner"]
    status: Literal["complete", "partial", "failed", "cancelled", "skipped"]
    sources: int = Field(ge=0, le=3)
    reused: int = Field(ge=0, le=3)


class ChatCompletionResponse(BaseModel):
    reply_preview: Optional[str] = None
    skill_preview: Optional[str] = None
    review: Optional[ReviewView] = None
    specialists: Optional[List[SpecialistOutcome]] = None
    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:12]}")
    object: str = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str = ""
    choices: List[Choice] = Field(default_factory=list)
    usage: UsageInfo = Field(default_factory=UsageInfo)
    complexity: Optional[ComplexityInfo] = None
    verification: Optional[
        Literal["passed", "corrected", "uncertain", "unavailable"]
    ] = None
    tool_outcomes: Optional[List[ToolOutcome]] = None
    interruption_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Streaming chunk models
# ---------------------------------------------------------------------------


class DeltaMessage(BaseModel):
    role: Optional[str] = None
    content: Optional[str] = None
    # Streaming tool_calls (OpenAI delta shape, with `index`). Present only
    # on streamed raw function-calling responses (stream:true + tools).
    tool_calls: Optional[List[Dict[str, Any]]] = None


class StreamChoice(BaseModel):
    index: int = 0
    delta: DeltaMessage
    finish_reason: Optional[str] = None


class ChatCompletionChunk(BaseModel):
    id: str = ""
    object: str = "chat.completion.chunk"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str = ""
    choices: List[StreamChoice] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Models endpoint
# ---------------------------------------------------------------------------


class ModelObject(BaseModel):
    id: str
    object: str = "model"
    created: int = Field(default_factory=lambda: int(time.time()))
    owned_by: str = "friday"


class ModelListResponse(BaseModel):
    object: str = "list"
    data: List[ModelObject] = Field(default_factory=list)


__all__ = [
    "ChatCompletionChunk",
    "ChatCompletionRequest",
    "ChatCompletionResponse",
    "ChatMessage",
    "Choice",
    "ChoiceMessage",
    "ComplexityInfo",
    "DeltaMessage",
    "ModelListResponse",
    "ModelObject",
    "StreamChoice",
    "UsageInfo",
]
