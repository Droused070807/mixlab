import json
import random
import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf

from audio_engine.mixing_technique_research import (
    prepare, render
)

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
OUTPUT = ROOT / "previews/automix_v4_validation"

SR = 44100
SEED = 941
MODES = ["SMOOTH", "BASS_SWAP"]

ranking = json.loads(
    (BASE / "transition_ranking_v3.json").read_text()
)

previous = json.loads(
    (BASE / "automix_v3_evaluation.json").read_text()
)

def pair(c):
    return (
        c["outgoingAudioId"],
        c["incomingAudioId"]
    )

def unordered(c):
    return tuple(sorted(pair(c)))

heard = {
    pair(r["candidate"])
    for r in previous["results"]
}

heard_unordered = {
    unordered(r["candidate"])
    for r in previous["results"]
}

selected = []
used = set()

# Prefer entirely unheard song combinations.
# Then allow previously unheard directions.
for strict in [True, False]:
    for c in ranking["candidates"]:
        if len(selected) >= 6:
            break

        if pair(c) in heard:
            continue

        if unordered(c) in used:
            continue

        if strict and unordered(c) in heard_unordered:
            continue

        selected.append({
            "candidate": c,
            "unheardCombination":
                unordered(c) not in heard_unordered
        })

        used.add(unordered(c))

assert selected, "No eligible unheard pairs"

OUTPUT.mkdir(parents=True, exist_ok=True)

jobs = [
    (i, mode)
    for i in range(len(selected))
    for mode in MODES
]

random.Random(SEED).shuffle(jobs)

manifest = []

# Render one pair at a time to limit memory usage.
for i, entry in enumerate(selected):
    c = entry["candidate"]

    parts = prepare(c)

    versions = {
        mode: render(parts, mode)
        for mode in MODES
    }

    assert (
        versions["SMOOTH"].shape
        == versions["BASS_SWAP"].shape
    )

    peak = max(
        float(np.max(abs(a)))
        for a in versions.values()
    )

    assert peak > 0

    gain = min(1., .95/peak)

    for mode, audio in versions.items():
        number = jobs.index((i, mode)) + 1

        filename = f"Validation_{number:02d}.wav"
        dest = OUTPUT / filename

        audio *= gain

        sf.write(
            dest, audio, SR,
            subtype="PCM_24"
        )

        saved, rate = sf.read(
            dest,
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert saved.shape == audio.shape
        assert np.isfinite(saved).all()
        assert np.max(abs(saved)) <= .95001

        manifest.append({
            "file": filename,
            "pairId": i+1,
            "candidate": c,
            "technique": mode,
            "unheardCombination":
                entry["unheardCombination"],
            "duration": len(audio)/SR,
            "gain": gain,
            "peak": float(np.max(abs(saved))),
            "sha256": hashlib.sha256(
                dest.read_bytes()
            ).hexdigest()
        })

        print(
            "PASS",
            filename,
            f"| {len(audio)/SR:.2f}s",
            flush=True
        )

    del parts, versions, audio, saved

manifest.sort(key=lambda r: r["file"])

assert len(manifest) == 2*len(selected)

key = BASE / "automix_v4_validation_key.json"

key.write_text(json.dumps({
    "version": "9.4c",
    "status": "RESEARCH_ONLY",
    "seed": SEED,
    "renders": manifest,
    "promotionCriteria": {
        "minimumPairs": 6,
        "minimumBassSwapWins": 4,
        "maximumBassSwapLosses": 1,
        "minimumMeanImprovement": .5,
        "minimumBassSwapGoodRate": .67
    }
}, indent=2, allow_nan=False))

(OUTPUT / "LISTENING_SHEET.txt").write_text(
    "BLIND TECHNIQUE VALIDATION\n\n"
    "1 = Bad\n"
    "2 = Rough\n"
    "3 = Okay\n"
    "4 = Good\n"
    "5 = Seamless\n\n"
    + "\n".join(
        r["file"] + ": "
        for r in manifest
    )
    + "\n\nFavorite:\nNotes:\n"
)

print("\n===== VALIDATION RENDER COMPLETE =====")
print("New directional pairs:", len(selected))
print("Entirely unheard combinations:", sum(
    r["unheardCombination"] for r in selected
))
print("Previews:", len(manifest))
print("Techniques:", len(MODES))
print("Shared gain within each pair: YES")
print("Blind key saved separately")
print("Production modified: NO")
