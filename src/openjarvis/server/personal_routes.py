"""Single-profile memory controls behind the existing server authentication."""

import sqlite3
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from openjarvis.memory.controls import change
from openjarvis.memory.personal import Scope
from openjarvis.memory.recall import recall
from openjarvis.memory.relationships import link, references
from openjarvis.memory.summaries import summary
from openjarvis.memory.timeline import correct

router = APIRouter(prefix="/v1/personal-memory", tags=["personal memory"])


def access(
    request: Request,
    response: Response,
    project_id: str = Query("", max_length=128),
    conversation_id: str = Query("", max_length=128),
):
    response.headers["Cache-Control"] = "no-store"
    memory = request.app.state.personal_memory
    if memory is None:
        raise HTTPException(
            404, "Personal memory is disabled in the server configuration"
        )
    try:
        yield memory, Scope(memory.scope.owner, project_id, conversation_id)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            409, "A matching memory or connection already exists"
        ) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc


class Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )


class Entry(Input):
    text: str = Field(min_length=1, max_length=4000)
    kind: Literal["fact", "preference", "event", "commitment", "decision"] = "fact"
    occurred: float | None = Field(None, ge=0, le=253402300799)
    importance: float = Field(0.5, ge=0, le=1)


class Update(Input):
    action: Literal["confirm", "edit", "correct", "exclude", "share", "private"]
    text: str | None = Field(None, min_length=1, max_length=4000)
    effective: float | None = Field(None, ge=0)


class Connection(Input):
    entity: str | None = Field(None, max_length=32)
    kind: Literal["person", "project", "task", "event", "decision"] = "person"
    name: str = Field("", max_length=120)
    relation: str = Field("mentions", min_length=1, max_length=80)
    item_id: str | None = Field(None, pattern="^[a-f0-9]{12}$")


class Search(Input):
    query: str = Field("", max_length=1000)
    kind: str | None = Field(None, max_length=32)
    entity: str | None = Field(None, max_length=32)
    at: float | None = Field(None, ge=0, le=253402300799)
    semantic: StrictBool = False


def detail(m, scope, ident):
    row = m.get(ident, scope)
    if not row:
        raise HTTPException(404, "Memory not found")
    row.pop("fingerprint")
    return {**row, "entities": references(m, ident, scope)}


@router.get("")
def browse(offset: int = Query(0, ge=0), ctx=Depends(access)):
    m, scope = ctx
    with m.connect() as db:
        ids = [
            r[0]
            for r in db.execute(
                """SELECT id FROM memories WHERE scope=?
            AND (expires IS NULL OR expires>?)
                ORDER BY learned DESC,id LIMIT 26 OFFSET ?""",
                (scope.key, time.time(), offset),
            )
        ]
    return {
        "settings": m.options(),
        "more": len(ids) > 25,
        "records": [detail(m, scope, ident) for ident in ids[:25]],
    }


@router.patch("/settings")
def settings(body: dict[str, StrictBool], ctx=Depends(access)):
    return ctx[0].configure(**body)


@router.post("/search")
def find(body: Search, ctx=Depends(access)):
    m, scope = ctx
    result = recall(m, scope=scope, **body.model_dump())
    return {
        "records": [detail(m, scope, row["id"]) for row in result.records],
        "clarification": result.clarification,
    }


@router.get("/summary/{period}")
def summarize(period: str, ctx=Depends(access)):
    return summary(ctx[0], period, scope=ctx[1])


@router.post("", status_code=201)
def add(body: Entry, ctx=Depends(access)):
    m, scope = ctx
    ident = m.save(scope=scope, **body.model_dump())
    if not ident:
        raise HTTPException(409, "That statement is excluded from memory")
    return detail(m, scope, ident)


@router.get("/{ident}")
def read(ident: str, ctx=Depends(access)):
    return detail(*ctx, ident)


@router.patch("/{ident}")
def update(ident: str, body: Update, ctx=Depends(access)):
    m, scope = ctx
    if body.action == "correct":
        ident = correct(
            m, ident, body.text or "", effective=body.effective, scope=scope
        )
    else:
        change(m, scope, ident, body.action, body.text)
    return detail(m, scope, ident)


@router.delete("/{ident}")
def forget(ident: str, ctx=Depends(access)):
    change(*ctx, ident, "forget")
    return {"forgotten": True, "original_chats_preserved": True}


@router.post("/{ident}/links")
def connect(ident: str, body: Connection, ctx=Depends(access)):
    m, scope = ctx
    if body.item_id:
        from openjarvis.tools.item_store import ItemStore

        with ItemStore(str(m.items_path)) as store:
            item = store.get_item(body.item_id)
        if not item or item.item_type != body.kind or body.entity:
            raise HTTPException(422, "Select an existing item of the specified type")
        body.name = item.title
    entity = link(m, ident, scope=scope, **body.model_dump())
    return {"entity": entity}
