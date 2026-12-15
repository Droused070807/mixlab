import json
import random
import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf

from audio_engine.mixing_technique_research import (
    prepare,
    render
)

BASE = Path("research/audio/beat_research")
OUTPUT = Path(
    "research/audio/previews/structure_validation"
)

SR = 44100
SEED = 962
MAX_PAIRS = 6

source = BASE / "structure_ranking.json"
data = json.loads(source.read_text())

assert data["version"] == "9.6a"

# Verify the upstream research inputs.
for name, expected in data["sourceHashes"].items():
    actual = hashlib.sha256(
        (BASE / name).read_bytes()
    ).hexdigest()

    assert actual == expected, name

# Avoid repeatedly testing the same combination.
selected = []
seen = set()

for row in data["comparisons"]:
    a = row["baseline"]
    b = row["challenger"]

    assert a["candidateId"] != b["candidateId"]

    assert a["outgoingAudioId"] == b["outgoingAudioId"]
    assert a["incomingAudioId"] == b["incomingAudioId"]

    pair = tuple(sorted([
        a["outgoingAudioId"],
        a["incomingAudioId"]
    ]))

    if pair in seen:
        continue

    seen.add(pair)
    selected.append(row)

    if len(selected) == MAX_PAIRS:
        break

assert len(selected) == MAX_PAIRS, (
    "Insufficient distinct changed combinations"
)

OUTPUT.mkdir(parents=True, exist_ok=True)

jobs = []

for i, row in enumerate(selected, 1):
    for mode, key in [
        ("BASELINE", "baseline"),
        ("STRUCTURE", "challenger")
    ]:
        jobs.append({
            "pairId": i,
            "placement": mode,
            "candidate": row[key]
        })

random.Random(SEED).shuffle(jobs)

for i, job in enumerate(jobs, 1):
    job["file"] = f"Placement_{i:02d}.wav"

manifest = []

for pair_id in range(1, MAX_PAIRS+1):
    group = [
        j for j in jobs
        if j["pairId"] == pair_id
    ]

    rendered = []

    for job in group:
        c = job["candidate"]

        assert c["individualBarValidation"] == "PASS"

        parts = prepare(c)
        audio = render(parts, "SMOOTH")

        assert audio.ndim == 2
        assert audio.shape[1] == 2
        assert np.isfinite(audio).all()

        peak = float(np.max(np.abs(audio)))

        assert peak > 0

        rendered.append((job, audio, peak))

    # Shared gain prevents independent peak
    # normalization from favoring either placement.
    gain = min(
        1.,
        .95/max(r[2] for r in rendered)
    )

    for job, audio, peak in rendered:
        audio = audio*gain

        dest = OUTPUT / job["file"]

        sf.write(
            dest,
            audio,
            SR,
            subtype="PCM_24"
        )

        check, rate = sf.read(
            dest, dtype="float32"
        )

        assert rate == SR
        assert check.shape == audio.shape
        assert np.isfinite(check).all()

        final_peak = float(np.max(np.abs(check)))

        assert final_peak <= .951

        manifest.append({
            **job,
            "technique": "SMOOTH",
            "duration": len(audio)/SR,
            "gain": gain,
            "peak": final_peak,
            "sha256": hashlib.sha256(
                dest.read_bytes()
            ).hexdigest()
        })

    print(
        f"PASS pair {pair_id}/6",
        "| Both placements rendered",
        flush=True
    )

manifest.sort(key=lambda r: r["file"])

assert len(manifest) == 12

key = BASE / "structure_validation_key.json"

key.write_text(json.dumps({
    "version": "9.6b",
    "status": "RESEARCH_ONLY",
    "seed": SEED,
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "renders": manifest,
    "promotionCriteria": {
        "minimumPairs": 6,
        "minimumStructureWins": 4,
        "maximumStructureLosses": 1,
        "minimumMeanImprovement": .5,
        "minimumGoodCount": 4
    }
}, indent=2, allow_nan=False))

(OUTPUT / "LISTENING_SHEET.txt").write_text(
    "1 = Bad\n"
    "2 = Rough\n"
    "3 = Okay\n"
    "4 = Good\n"
    "5 = Seamless\n\n"
    + "\n".join(
        r["file"] + ": "
        for r in manifest
    )
)

print("\n===== STRUCTURE VALIDATION READY =====")
print("Distinct song combinations:", len(selected))
print("Baseline previews: 6")
print("Structure-aware previews: 6")
print("Mixing technique: SMOOTH")
print("Total previews:", len(manifest))
print("Blind key saved separately")
print("Production modified: NO")
