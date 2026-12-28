"""Plan transitions without loading the audio stack in the web server."""
from functools import lru_cache
import json
from pathlib import Path
import subprocess
import sys

RESEARCH = Path(__file__).resolve().parents[1] / "research/audio/beat_research/transition_intelligence.json"


@lru_cache(maxsize=4)
def approved_cues(path, modified):
    return [row for row in json.loads(path.read_text())["recommendations"]
            if row["status"] == "LISTENER_APPROVED"]


def plan(a, b, research=RESEARCH):
    if a["audioId"] == b["audioId"]:
        raise ValueError("Choose two different recordings.")
    benchmark = Path(__file__).parent / "benchmarks/overlap_v1.json"
    if research == RESEARCH and benchmark.is_file():
        data = json.loads(benchmark.read_text())
        for clip in data["clips"]:
            if (clip["status"] == "LISTENER_APPROVED"
                    and clip["outgoingAudioId"] == a["audioId"]
                    and clip["incomingAudioId"] == b["audioId"]):
                return dict(startA=clip["outgoingStart"], startB=clip["incomingStart"],
                            duration=round(clip["outgoingEnd"] - clip["outgoingStart"], 5),
                            ratio=clip["incomingTimeRatio"], suggested=data["recipe"]["technique"],
                            approved=True)
    if research.is_file():
        for row in approved_cues(research, research.stat().st_mtime_ns):
            c = row["candidate"]
            if (row["status"] == "LISTENER_APPROVED"
                    and c["outgoingAudioId"] == a["audioId"]
                    and c["incomingAudioId"] == b["audioId"]):
                return dict(startA=c["outgoingStart"], startB=c["incomingStart"],
                            duration=round(c["outgoingEnd"] - c["outgoingStart"], 4),
                            ratio=c["incomingTimeRatio"], suggested=row["technique"],
                            approved=True)

    # Compare local intervals instead of relying on the whole-song BPM.
    def window(track, outgoing):
        beats = track["beats"]
        if len(beats) < 33:
            raise ValueError("Need at least 33 detected beats on each deck.")
        index = (len(beats) - 33) // 4 * 4 if outgoing else 0
        grid = beats[index:index + 17]
        span = grid[-1] - grid[0]
        drift = max(abs(t - grid[0] - i * span / 16) for i, t in enumerate(grid))
        if span <= 0 or drift > .12:
            raise ValueError("Beat timing is too irregular here. Try the manual decks.")
        return grid[0], grid[-1] - grid[0]

    start_a, length = window(a, True)
    start_b, incoming = window(b, False)
    ratio = length / incoming
    if not .92 <= ratio <= 1.08:
        raise ValueError("Tempo gap exceeds 8%. Try a closer pair or use the manual decks.")
    return dict(startA=start_a, startB=start_b, duration=round(length, 5),
                ratio=ratio, suggested="SMOOTH", approved=False)


def render(paths, cue, technique, output, diagnostics=False):
    import numpy as np
    import soundfile as sf
    from .preview_dsp import blend, sample, stretch, SR

    def decode(path, start, duration):
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-nostdin", "-ss", str(start), "-i", path,
            "-t", str(duration), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"
        ], timeout=25)
        return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)

    lead = min(5, cue["startA"])
    duration, ratio = cue["duration"], cue["ratio"]
    a = decode(paths[0], cue["startA"]-lead, lead+duration+.1)
    b = stretch(decode(paths[1], cue["startB"], (duration+5)/ratio), ratio)
    b = b * cue.get("gainB", 1)  # optional level match to Deck A
    offset, n = sample(lead), sample(duration)
    if len(a) < offset+n or len(b) < n:
        raise ValueError("Recording ends before transition finishes")
    if diagnostics:
        from .overlap_metrics import bass_overlap
        mix, left, right = blend(a[offset:offset+n], b[:n], technique, return_contributions=True)
        report = {"bassOverlap": bass_overlap(left, right, SR),
                  "vocalCollision": {"status": "unavailable", "reason": "Aligned processed vocal stems required"},
                  "renderedBeatAlignment": {"status": "not_measured"}}
    else:
        mix = blend(a[offset:offset+n], b[:n], technique)
    audio = np.concatenate([a[:offset], mix, b[n:]])
    if not np.isfinite(audio).all():
        raise ValueError("Non-finite audio")
    ramp = np.linspace(0, 1, sample(.03))[:, None]
    audio[:len(ramp)] *= ramp
    audio[-len(ramp):] *= ramp[::-1]
    audio /= max(1, np.max(np.abs(audio)) / .96)
    sf.write(output, audio, SR, subtype="PCM_16")
    if diagnostics:
        print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    render(sys.argv[1:3], json.loads(sys.argv[3]), sys.argv[4], sys.argv[5], diagnostics="--diagnostics" in sys.argv[6:])
