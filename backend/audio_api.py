import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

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


@router.get("/library")
def library():
    tracks = []

    for path in sorted(ANALYSIS.glob("*.json")):
        try:
            result = load_analysis(path.stem)
            resolve_audio(result)

            tracks.append({
                "audioId": result["audioId"],
                "title": result["title"],
                "artist": result["artist"],
                "duration": result["duration"],
                "tempo": result["tempo"],
                "pitch": result["pitch"],
                "waveformBins": len(
                    result["waveform"]["max"]
                ),
                "analysisVersion": result["version"],
                "source": "Local audio",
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
