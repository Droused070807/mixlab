import json
import random
import hashlib
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
OUTPUT = ROOT / "previews/phrase_validation"

SR = 44100
CONTEXT = 8
SEED = 952

data = json.loads(
    (BASE / "phrase_intelligence.json").read_text()
)

rng = random.Random(SEED)

tracks = data["tracks"]
selected = []
used = set()

def eligible(track, t):
    return CONTEXT <= t <= track["duration"]-CONTEXT

# Select strong boundaries from different songs.
for track in tracks:
    candidates = [
        b for b in track["boundaries"]
        if b["localFourBeatGrid"]
        and eligible(track, b["seconds"])
    ]

    if not candidates:
        continue

    b = max(
        candidates,
        key=lambda b: b["novelty"]
    )

    selected.append({
        "filename": track["filename"],
        "audioId": track["audioId"],
        "seconds": b["seconds"],
        "type": b["type"],
        "novelty": b["novelty"],
        "group": "DETECTED"
    })

    used.add(track["audioId"])

selected.sort(
    key=lambda r: -r["novelty"]
)

selected = selected[:8]

assert len(selected) == 8

# Controls: downbeats away from detected changes.
control_tracks = [
    t for t in tracks
    if t["audioId"] in {
        r["audioId"] for r in selected
    }
]

rng.shuffle(control_tracks)

for track in control_tracks:
    if sum(
        r["group"] == "CONTROL"
        for r in selected
    ) >= 4:
        break

    boundaries = [
        b["seconds"]
        for b in track["boundaries"]
    ]

    options = [
        b["start"]
        for b in track["bars"]
        if b["beatCount"] == 4
        and eligible(track, b["start"])
        and all(
            abs(b["start"]-t) >= 10
            for t in boundaries
        )
    ]

    if not options:
        continue

    selected.append({
        "filename": track["filename"],
        "audioId": track["audioId"],
        "seconds": rng.choice(options),
        "type": "ORDINARY_DOWNBEAT",
        "novelty": None,
        "group": "CONTROL"
    })

assert len(selected) == 12

rng.shuffle(selected)

OUTPUT.mkdir(parents=True, exist_ok=True)

manifest = []

for i, row in enumerate(selected, 1):
    source = ROOT / "input" / row["filename"]

    assert hashlib.sha256(
        source.read_bytes()
    ).hexdigest() == row["audioId"]

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-i", str(source),
        "-f", "f32le",
        "-ac", "2",
        "-ar", str(SR),
        "-"
    ])

    audio = np.frombuffer(
        raw, dtype="<f4"
    ).reshape(-1, 2)

    center = round(row["seconds"]*SR)

    start = center-CONTEXT*SR
    end = center+CONTEXT*SR

    assert start >= 0
    assert end <= len(audio)

    clip = audio[start:end].copy()

    assert np.isfinite(clip).all()

    fade = int(.05*SR)

    clip[:fade] *= np.linspace(
        0, 1, fade
    )[:, None]

    clip[-fade:] *= np.linspace(
        1, 0, fade
    )[:, None]

    peak = float(np.max(abs(clip)))
    assert peak > 0

    clip *= min(1., .95/peak)

    name = f"Phrase_{i:02d}.wav"
    dest = OUTPUT / name

    sf.write(
        dest, clip, SR,
        subtype="PCM_24"
    )

    manifest.append({
        **row,
        "file": name,
        "boundaryAtSeconds": CONTEXT,
        "duration": len(clip)/SR,
        "sha256": hashlib.sha256(
            dest.read_bytes()
        ).hexdigest()
    })

    print(
        "PASS", name,
        f"| {len(clip)/SR:.2f}s",
        flush=True
    )

key = BASE / "phrase_validation_key.json"

key.write_text(json.dumps({
    "version": "9.5b",
    "status": "RESEARCH_ONLY",
    "seed": SEED,
    "previews": manifest
}, indent=2, allow_nan=False))

(OUTPUT / "LISTENING_SHEET.txt").write_text(
    "Listen for a musical change at 00:08.\n\n"
    "1 = No meaningful change\n"
    "2 = Minor change\n"
    "3 = Noticeable change\n"
    "4 = Clear section change\n"
    "5 = Major musical transition\n\n"
    + "\n".join(
        r["file"] + ": "
        for r in manifest
    )
)

print("\n===== PHRASE VALIDATION READY =====")
print("Detected boundaries: 8")
print("Control downbeats: 4")
print("Previews:", len(manifest))
print("Target timestamp: 8 seconds")
print("Blind key saved separately")
print("Production modified: NO")
