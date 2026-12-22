"""Only an explicit UI decision can create an external draft."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from openjarvis.agents.specialists.replies import ReplyError

router = APIRouter(prefix="/v1/chat/replies", tags=["chat"])


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    approved: bool
    index: int = Field(ge=0, le=2)
    action: Literal["local", "save"]
    destination: dict[str, str] = Field(max_length=5)
    body: str = Field(min_length=1, max_length=4000)


def _call(request, response, method, token, *args):
    response.headers["Cache-Control"] = "no-store"
    try:
        reviews = request.app.state.reply_reviews
        return getattr(reviews, method)(token, *args)
    except ReplyError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/{token}")
def review(token: str, request: Request, response: Response):
    return _call(request, response, "view", token)


@router.post("/{token}")
def approve(token: str, decision: Decision, request: Request, response: Response):
    return _call(request, response, "decide", token, decision)


@router.delete("/{token}")
def discard(token: str, request: Request, response: Response):
    _call(request, response, "discard", token)
    return {"status": "discarded"}
