import json
import hashlib
import math
import logging
from array import array
from functools import lru_cache
import os
import re
import subprocess
import tempfile
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from audio_engine.library import input_root, analysis_root
from backend.recording_identity import RecordingIndex

from audio_engine.preview import plan

logger = logging.getLogger("mixlab.audio")

router = APIRouter(prefix="/api/audio", tags=["audio"])

ROOT = Path(__file__).resolve().parents[1]
INPUT = input_root()
ANALYSIS = analysis_root()

ID_PATTERN = re.compile(r"^[a-f0-9]{64}$")

MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
}


def load_analysis(audio_id):
    if not ID_PATTERN.fullmatch(audio_id):
        raise HTTPException(400, "Invalid audio ID")

    path = ANALYSIS / f"{audio_id}.json"

    if not path.is_file():
        raise HTTPException(404, "Analysis not found")

    return cached_analysis(path, audio_id, path.stat().st_mtime_ns)


@lru_cache(maxsize=8)
def cached_analysis(path, audio_id, modified):
    try:
        result = json.loads(path.read_text())

        if result.get("audioId") != audio_id:
            raise ValueError("Audio ID mismatch")

        return result

    except (ValueError, OSError):
        raise HTTPException(500, "Invalid analysis file")


def resolve_audio(result):
    filename = result.get("filename", "")

    if not isinstance(filename, str) or not filename or Path(filename).is_absolute() or ".." in Path(filename).parts:
        raise HTTPException(400, "Invalid audio filename")

    path = (INPUT / filename).resolve()

    if not path.is_relative_to(INPUT.resolve()):
        raise HTTPException(403, "Invalid audio path")

    if not path.is_file():
        raise HTTPException(404, "Audio file not found")

    if path.suffix.lower() not in MEDIA_TYPES:
        raise HTTPException(415, "Unsupported audio format")
    stat = path.stat()
    if ("fileSize" in result and result["fileSize"] != stat.st_size or
        "fileMtimeNs" in result and result["fileMtimeNs"] != stat.st_mtime_ns):
        raise HTTPException(409, "Audio changed; run library analysis again")

    return path


@lru_cache(maxsize=256)
def compact_track(path, modified):
    # Keep compact arrays for ranking, leaving full waveforms to the deck endpoint.
    full = load_analysis(path.stem)
    feat = full["features"]
    return {**{k:v for k,v in full.items() if k not in ("waveform", "features")},
            "waveformBins": len(full["waveform"]["max"]),
            "features": {"frameStepSeconds": feat["frameStepSeconds"],
                         "rms": array("d", feat["rms"]),
                         "onsetStrength": array("d", feat["onsetStrength"]),
                         "frequencyBands": {k: array("d", v) for k,v in feat["frequencyBands"].items()}}}



@lru_cache(maxsize=4096)
def identity_summary(path, modified):
    """Only cache small metadata for identity queries; rankers load DSP arrays separately."""
    full = load_analysis(path.stem)
    return {**{k:full[k] for k in ("audioId","title","artist","duration","tempo","pitch","version","filename")},
            **{k:full[k] for k in ("fileSize","fileMtimeNs","isrc") if k in full},
            "waveformBins":len(full["waveform"]["max"])}


@router.get("/library")
def library():
    tracks = []
    sources = ROOT / "audio_engine/library_sources.json"
    credits = {item["sha256"]: item for item in json.loads(sources.read_text())} if sources.exists() else {}

    for path in sorted(ANALYSIS.glob("*.json")):
        try:
            result = identity_summary(path, path.stat().st_mtime_ns)
            resolve_audio(result)

            tracks.append({
                "audioId": result["audioId"],
                "title": result["title"],
                "artist": result["artist"],
                "isrc": result.get("isrc", ""),
                "duration": result["duration"],
                "tempo": result["tempo"],
                "pitch": result["pitch"],
                "waveformBins": result["waveformBins"],
                "analysisVersion": result["version"],
                "source": "Local audio",
                "credit": credits.get(result["audioId"]),
            })

        except (HTTPException, KeyError, TypeError, OSError):
            continue

    return {
        "status": "ready",
        "count": len(tracks),
        "tracks": tracks,
    }



class RecordingRequest(BaseModel):
    spotifyId: str | None = Field(default=None, max_length=128)
    catalogId: str | None = Field(default=None, max_length=128)
    audioId: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    isrc: str | None = Field(default=None, max_length=32)
    title: str = Field(default="", max_length=500)
    artists: str = Field(default="", max_length=1000)
    duration: float = Field(default=0, ge=0, le=86400)


class RecordingBatch(BaseModel):
    tracks: list[RecordingRequest] = Field(max_length=250)


@router.post("/resolve")
def resolve_recordings(body: RecordingBatch):
    index = RecordingIndex(library()["tracks"])
    return {"results": [index.resolve(request.model_dump()) for request in body.tracks]}


@router.get("/analysis/{audio_id}")
def analysis(audio_id: str):
    return load_analysis(audio_id)


@router.get("/stream/{audio_id}")
def stream(audio_id: str):
    result = load_analysis(audio_id)
    path = resolve_audio(result)

    return FileResponse(
        path,
        media_type=MEDIA_TYPES[path.suffix.lower()],
        headers={"Cache-Control": "private, no-store"},
    )


RENDER_SLOT = BoundedSemaphore(1)


TECHNIQUES = ("SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP")


def prepare_pair(a, b):
    tracks = [load_analysis(key) for key in (a, b)]
    paths = [resolve_audio(track) for track in tracks]
    try:
        cue = plan(*tracks)
        values = [cue[key] for key in ("startA", "startB", "duration", "ratio")]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise ValueError("Invalid cue timing.")
        start_a, start_b, duration, ratio = values
        if (min(start_a, start_b) < 0 or duration <= 0 or not .92 <= ratio <= 1.08
                or start_a + duration > tracks[0]["duration"] + .001
                or start_b + duration / ratio > tracks[1]["duration"] + .001
                or cue["suggested"] not in TECHNIQUES):
            raise ValueError("Cue exceeds recording bounds or supported timing.")
        # Bind to exact directional IDs, cue recipe and current file/analysis revisions.
        revisions = []
        for key, path in zip((a, b), paths):
            stat = path.stat()
            revisions.append([key, stat.st_size, stat.st_mtime_ns,
                              (ANALYSIS / f"{key}.json").stat().st_mtime_ns])
        token = hashlib.sha256(json.dumps([revisions, cue], sort_keys=True).encode()).hexdigest()
        return paths, {**cue, "planId": token}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (KeyError, TypeError, OSError, IndexError) as exc:
        raise HTTPException(422, "Invalid or missing beat analysis.") from exc


class TransitionPair(BaseModel):
    pairId: str = Field(min_length=1, max_length=300)
    outgoing: RecordingRequest
    incoming: RecordingRequest


class TransitionQueue(BaseModel):
    pairs: list[TransitionPair] = Field(min_length=1, max_length=50)


@router.post("/transitions/plan")
def plan_queue(body: TransitionQueue):
    if len({pair.pairId for pair in body.pairs}) != len(body.pairs):
        raise HTTPException(422, "Duplicate transition pair ID.")
    index = RecordingIndex(library()["tracks"])
    results = []
    for pair in body.pairs:
        a, b = [index.resolve(item.model_dump()) for item in (pair.outgoing, pair.incoming)]
        row = {"pairId": pair.pairId, "outgoing": a, "incoming": b,
               "rendered": False, "cue": None}
        if any(r["status"] in ("candidate", "ambiguous") for r in (a, b)):
            row.update(status="review_required", reason="Local recording identity needs review.")
        elif any(r["status"] != "linked" for r in (a, b)):
            row.update(status="metadata_only", reason="Both exact local recordings are required.")
        else:
            try:
                _, cue = prepare_pair(a["audioId"], b["audioId"])
                row.update(status="plan_available", cue=cue,
                           reason="Timing checked; listen to verify the blend.")
            except HTTPException as exc:
                row.update(status="incompatible" if exc.status_code == 422 else "unavailable",
                           reason=str(exc.detail))
        results.append(row)
    return {"contractVersion": "1.0", "results": results}


@router.get("/transition/{a}/{b}")
def transition(a: str, b: str):
    return prepare_pair(a, b)[1]


@router.post("/transition/{a}/{b}/{technique}")
def preview(a: str, b: str, technique: Literal["SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP"],
            planId: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$")):
    paths, cue = prepare_pair(a, b)
    if planId is not None and planId != cue["planId"]:
        raise HTTPException(409, "Transition plan changed. Validate again before rendering.")
    python = Path(os.getenv("MIXLAB_AUDIO_PYTHON", ROOT / ".venv-audio/bin/python"))
    if not python.is_file():
        raise HTTPException(503, "Install the .venv-audio environment first.")
    if not RENDER_SLOT.acquire(blocking=False):
        raise HTTPException(429, "Another preview is rendering. Try again shortly.")
    try:
        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder) / "preview.wav"
            subprocess.run([python, "-m", "audio_engine.preview", *paths,
                            json.dumps(cue), technique, wav],
                           check=True, cwd=ROOT, timeout=90)
            return Response(wav.read_bytes(), media_type="audio/wav")
    except (OSError, subprocess.SubprocessError) as exc:
        logger.exception("direct_render_failed a=%s b=%s technique=%s", a, b, technique)
        raise HTTPException(503, "Render failed. Check the audio server log and FFmpeg/Rubber Band installation.") from exc
    finally:
        RENDER_SLOT.release()


@router.post("/matches/{audio_id}")
def matches(audio_id: str, votes: dict[str, Literal["like", "avoid", "neutral"]],
            mode: Literal["personal", "two_stage", "hybrid", "classic"] = "classic"):
    from audio_engine.compatibility import rank

    seed = load_analysis(audio_id)
    resolve_audio(seed)

    def recordings():
        for path in sorted(ANALYSIS.glob("*.json")):
            try:
                track = compact_track(path, path.stat().st_mtime_ns)
                resolve_audio(track)
            except (HTTPException, KeyError, TypeError, OSError):
                continue
            yield track

    return rank(seed, recordings(), votes, mode)
