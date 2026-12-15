import json
from array import array
from functools import lru_cache
import os
import re
import subprocess
import tempfile
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse

from audio_engine.preview import plan

router = APIRouter(prefix="/api/audio", tags=["audio"])

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "research/audio/input"
ANALYSIS = ROOT / "research/audio/analysis"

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

    if not filename or Path(filename).name != filename:
        raise HTTPException(400, "Invalid audio filename")

    path = (INPUT / filename).resolve()

    if not path.is_relative_to(INPUT.resolve()):
        raise HTTPException(403, "Invalid audio path")

    if not path.is_file():
        raise HTTPException(404, "Audio file not found")

    if path.suffix.lower() not in MEDIA_TYPES:
        raise HTTPException(415, "Unsupported audio format")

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


@router.get("/library")
def library():
    tracks = []
    sources = ROOT / "audio_engine/library_sources.json"
    credits = {item["sha256"]: item for item in json.loads(sources.read_text())} if sources.exists() else {}

    for path in sorted(ANALYSIS.glob("*.json")):
        try:
            result = compact_track(path, path.stat().st_mtime_ns)
            resolve_audio(result)

            tracks.append({
                "audioId": result["audioId"],
                "title": result["title"],
                "artist": result["artist"],
                "duration": result["duration"],
                "tempo": result["tempo"],
                "pitch": result["pitch"],
                "waveformBins": result["waveformBins"],
                "analysisVersion": result["version"],
                "source": "Local audio",
                "credit": credits.get(result["audioId"]),
            })

        except (HTTPException, KeyError, TypeError):
            continue

    return {
        "status": "ready",
        "count": len(tracks),
        "tracks": tracks,
    }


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


def prepare_pair(a, b):
    tracks = [load_analysis(key) for key in (a, b)]
    paths = [resolve_audio(track) for track in tracks]
    try:
        return paths, plan(*tracks)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/transition/{a}/{b}")
def transition(a: str, b: str):
    return prepare_pair(a, b)[1]


@router.post("/transition/{a}/{b}/{technique}")
def preview(a: str, b: str, technique: Literal["SMOOTH", "BASS_SWAP", "CUT", "HP_CENTER_OVERLAP"]):
    paths, cue = prepare_pair(a, b)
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
