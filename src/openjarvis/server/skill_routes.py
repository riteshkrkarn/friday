"""Review and manage individual GitHub skills in the local Chat agent."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool

from openjarvis.skills.sources.public_github import ReviewError

router = APIRouter(prefix="/v1/skills", tags=["skills"])


class Preview(BaseModel):
    url: str = Field(min_length=1, max_length=500)


class Approval(BaseModel):
    preview_id: str
    id: str
    commit: str
    approved: StrictBool
    cue: str | None = None


def _call(request, method, *args):
    store = getattr(request.app.state, "repository_skills", None)
    if store is None:
        raise HTTPException(
            409, "Enable skills and the native Friday Chat agent first."
        )
    try:
        return getattr(store, method)(*args)
    except ReviewError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("")
def list_skills(request: Request):
    from openjarvis.core.registry import SkillRegistry

    store = getattr(request.app.state, "repository_skills", None)
    installed = store.installed() if store else []
    return {
        "available": store is not None,
        "skills": [
            *installed,
            *({"name": name} for name in sorted(SkillRegistry.keys())),
        ],
    }


@router.post("/preview")
def preview(body: Preview, request: Request):
    return _call(request, "preview", body.url)


@router.get("/previews/{token}")
def review(token: str, request: Request):
    return _call(request, "review", token)


@router.post("")
def install(body: Approval, request: Request):
    if not body.approved:
        raise HTTPException(400, "Approve the selected skill first.")
    return _call(request, "install", body.preview_id, body.id, body.commit, body.cue)


@router.post("/{key}/{action}")
def manage(key: str, action: str, commit: str, request: Request):
    if action not in {"enable", "disable", "test", "rollback"}:
        raise HTTPException(404, "Unknown skill action.")
    return _call(request, "change", key, action, commit)


@router.delete("/{key}")
def remove(key: str, commit: str, request: Request):
    return _call(request, "change", key, "remove", commit)
