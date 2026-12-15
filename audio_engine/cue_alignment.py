import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/audio/beat_research"

cues = json.loads(
    (BASE / "cue_benchmark.json").read_text()
)

grids = {
    r["audioId"]: r
    for r in json.loads(
        (BASE / "pretrained_beat_benchmark.json").read_text()
    )
}

results = []

for track in cues:
    grid = grids[track["audioId"]]

    beats = np.asarray(grid["beats"], dtype=float)
    downbeats = np.asarray(grid["downbeats"], dtype=float)

    assert len(beats) > 0
    assert len(downbeats) > 0
    assert np.isfinite(beats).all()
    assert np.isfinite(downbeats).all()
    assert np.all(np.diff(beats) > 0)
    assert np.all(np.diff(downbeats) > 0)

    duration = track["duration"]

    print("\n=====", track["filename"], "=====")

    aligned = []

    for cue in track["cues"]:
        raw = cue["seconds"]

        beat_idx = int(np.argmin(abs(beats - raw)))
        bar_idx = int(np.argmin(abs(downbeats - raw)))

        beat = float(beats[beat_idx])
        bar = float(downbeats[bar_idx])

        error = abs(bar - raw)

        status = (
            "STRONG" if error <= 0.10
            else "NEAR" if error <= 0.25
            else "WEAK"
        )

        valid_bar = 0 <= bar <= duration

        entry = {
            "rawSeconds": raw,
            "modelScore": cue["modelScore"],
            "nearestBeatSeconds": beat,
            "nearestDownbeatSeconds": bar,
            "beatOffsetMs": round((beat - raw) * 1000, 2),
            "downbeatOffsetMs": round((bar - raw) * 1000, 2),
            "barIndex": bar_idx,
            "alignment": status,
            "validDownbeat": valid_bar,
            "eligible": valid_bar and error <= 0.25,
            "hasEightBarsAfter": (
                bar_idx + 8 < len(downbeats)
                and float(downbeats[bar_idx + 8]) <= duration
            ),
            "hasEightBarsBefore": bar_idx >= 8,
        }

        aligned.append(entry)

        print(
            f"Raw {raw:8.3f}s"
            f" | Bar {bar:8.3f}s"
            f" | Offset {entry['downbeatOffsetMs']:+8.2f}ms"
            f" | {status}"
        )

    eligible = [
        c for c in aligned if c["eligible"]
    ]

    print("\nTotal cues:", len(aligned))
    print("Eligible aligned cues:", len(eligible))

    for label in ["STRONG", "NEAR", "WEAK"]:
        print(
            label,
            sum(c["alignment"] == label for c in aligned)
        )

    results.append({
        "audioId": track["audioId"],
        "filename": track["filename"],
        "duration": duration,
        "status": "EXPERIMENTAL",
        "cues": aligned,
    })

output = BASE / "aligned_cues.json"

output.write_text(
    json.dumps(results, indent=2, allow_nan=False)
)

print("\n===== CUE ALIGNMENT COMPLETE =====")
print("Saved:", output)
print("Production modified: NO")
