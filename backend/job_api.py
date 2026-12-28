"""Nonblocking job submission, status and revision-checked private artifacts."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Literal

from backend.jobs import JobStore, QueueFull, digest
from backend.job_worker import RENDER_REVISION, current_cue, discover

router = APIRouter(prefix="/api/audio/jobs", tags=["audio jobs"])


class RenderRequest(BaseModel):
    a: str = Field(pattern=r"^[a-f0-9]{64}$")
    b: str = Field(pattern=r"^[a-f0-9]{64}$")
    technique: Literal["SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP"]
    planId: str = Field(pattern=r"^[a-f0-9]{64}$")
    retry: bool = False
    mode: Literal["baseline","experimental"] = "baseline"


def get_job(store, job_id):
    job = store.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return job


@router.get("/health")
def health():
    return JobStore().health()


@router.post("/scan", status_code=202)
def scan(retryFailed: bool = False):
    store = JobStore()
    return {"queued": discover(store, retry_failed=retryFailed), **store.health()}


@router.post("/render", status_code=202)
def enqueue_render(body: RenderRequest):
    payload = {**body.model_dump(exclude={"retry","mode"}), "revision": RENDER_REVISION}
    if body.mode=="experimental":payload["mode"]="experimental"
    current_cue(payload)
    store = JobStore()
    previous = store.get(digest(["render", payload]))
    revive = bool(previous and (
        previous["status"] == "failed" and body.retry or
        previous["status"] == "succeeded" and not (store.root / previous["result"]["artifact"]).is_file()
    ))
    try:
        return store.public(store.enqueue("render", payload, revive=revive))
    except QueueFull as exc:
        raise HTTPException(429, str(exc)) from exc


@router.get("/{job_id}")
def status(job_id: str):
    store = JobStore()
    return store.public(get_job(store, job_id))


@router.get("/{job_id}/wav")
def artifact(job_id: str):
    store = JobStore()
    job = get_job(store, job_id)
    if job["kind"] != "render" or job["status"] != "succeeded":
        raise HTTPException(409, "Preview is not ready.")
    current_cue(job["payload"])
    path = (store.root / job["result"]["artifact"]).resolve()
    if not path.is_relative_to(store.root) or not path.is_file():
        raise HTTPException(404, "Cached preview expired; submit again.")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control":"private, no-store"})
