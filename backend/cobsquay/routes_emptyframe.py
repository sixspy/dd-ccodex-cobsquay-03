from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from cobsquay.hoist.empty_frame_service import EmptyFrameService
from cobsquay.routes_auth import require_user
from cobsquay.stuffing.cut_03_double_end_empty import load_sample

router = APIRouter(prefix="/api/hoist/empty-frame", tags=["empty-frame"])
_svc = EmptyFrameService()


class PolicyBody(BaseModel):
    berth_id: int
    path: str = Field(min_length=1, max_length=1)


class IngestBody(BaseModel):
    berth_id: int
    hoist_label: str = Field(min_length=1, max_length=64)
    stream_hex: str = Field(min_length=1)
    path: str | None = None


class AdjudicateBody(BaseModel):
    event_id: int


@router.get("/sample")
def sample(_user=Depends(require_user)):
    row = load_sample()
    if not row:
        return {"ok": False, "error": "sample_missing"}
    return {"ok": True, "sample": row}


@router.get("/policy")
def get_policy(berth_id: int, _user=Depends(require_user)):
    return _svc.get_policy(berth_id)


@router.post("/policy")
def set_policy(body: PolicyBody, user=Depends(require_user)):
    return _svc.set_policy(berth_id=body.berth_id, path=body.path, actor=user["username"])


@router.post("/ingest")
def ingest(body: IngestBody, user=Depends(require_user)):
    return _svc.ingest_stream(
        berth_id=body.berth_id,
        hoist_label=body.hoist_label,
        stream_hex=body.stream_hex,
        path=body.path,
        actor=user["username"],
    )


@router.post("/adjudicate")
def adjudicate(body: AdjudicateBody, user=Depends(require_user)):
    return _svc.adjudicate(event_id=body.event_id, actor=user["username"])


@router.get("/status")
def status(berth_id: int, _user=Depends(require_user)):
    return _svc.status(berth_id)


@router.get("/events")
def events(berth_id: int, _user=Depends(require_user)):
    return {"items": _svc.list_events(berth_id)}
