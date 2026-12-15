import json
from pathlib import Path
from collections import Counter

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"

grids = json.loads(
    (BASE / "pretrained_beat_benchmark.json").read_text()
)

EPS = 1e-8

def robust_scale(x):
    x = np.asarray(x, dtype=float)
    med = np.median(x, axis=0)

    scale = (
        np.percentile(x, 75, axis=0)
        - np.percentile(x, 25, axis=0)
    )

    return np.clip(
        (x-med)/np.maximum(scale, .05),
        -5, 5
    )

def analyze(grid):
    aid = grid["audioId"]

    analysis = json.loads(
        (ROOT / "analysis" / f"{aid}.json").read_text()
    )

    assert analysis["audioId"] == aid

    duration = analysis["duration"]
    features = analysis["features"]

    step = features["frameStepSeconds"]

    rms = np.asarray(features["rms"])
    onset = np.asarray(features["onsetStrength"])
    centroid = np.asarray(features["spectralCentroid"])

    bands = features["frequencyBands"]

    matrix = np.column_stack([
        20*np.log10(rms+EPS),
        np.log1p(onset),
        np.log1p(centroid),
        *[
            np.asarray(bands[k])
            for k in [
                "bass", "lowMid", "mid",
                "highMid", "high"
            ]
        ]
    ])

    assert np.isfinite(matrix).all()

    times = np.arange(len(matrix))*step

    downbeats = np.asarray(
        grid["downbeats"], dtype=float
    )

    beats = np.asarray(
        grid["beats"], dtype=float
    )

    assert np.all(np.diff(downbeats) > 0)
    assert np.all(np.diff(beats) > 0)

    bars = []

    for i in range(len(downbeats)-1):
        start = downbeats[i]
        end = downbeats[i+1]

        mask = (times >= start) & (times < end)

        beat_count = int(np.sum(
            (beats >= start-.025)
            & (beats < end-.025)
        ))

        if mask.sum() < 3:
            continue

        bars.append({
            "index": i,
            "start": float(start),
            "end": float(end),
            "beatCount": beat_count,
            "features": np.mean(
                matrix[mask], axis=0
            ).tolist()
        })

    assert len(bars) >= 8

    raw = np.asarray([
        b["features"] for b in bars
    ])

    scaled = robust_scale(raw)

    smooth = gaussian_filter1d(
        scaled, sigma=.75, axis=0
    )

    novelty = np.zeros(len(bars))

    # Compare musical content on both sides
    # of each candidate boundary.
    for i in range(4, len(bars)-4):
        before = smooth[i-4:i].mean(axis=0)
        after = smooth[i:i+4].mean(axis=0)

        novelty[i] = np.sqrt(
            np.mean((after-before)**2)
        )

    threshold = max(
        .35,
        float(np.percentile(novelty, 75))
    )

    peaks, _ = find_peaks(
        novelty,
        height=threshold,
        prominence=.15,
        distance=4
    )

    boundaries = []

    for i in peaks:
        before = raw[i-4:i].mean(axis=0)
        after = raw[i:i+4].mean(axis=0)

        energy_change = float(after[0]-before[0])
        bass_change = float(after[3]-before[3])
        onset_change = float(after[1]-before[1])

        local_bars = bars[i-4:i+4]

        grid_valid = (
            all(b["beatCount"] == 4
                for b in local_bars)
            and all(
                b["index"] == a["index"]+1
                for a,b in zip(
                    local_bars, local_bars[1:]
                )
            )
        )

        if energy_change >= 3 and bass_change >= .02:
            label = "ENERGY_RISE"

        elif energy_change <= -3:
            label = "ENERGY_FALL"

        else:
            label = "TEXTURE_CHANGE"

        boundaries.append({
            "seconds": bars[i]["start"],
            "barIndex": bars[i]["index"],
            "novelty": float(novelty[i]),
            "energyChangeDb": energy_change,
            "bassRatioChange": bass_change,
            "onsetChange": onset_change,
            "localFourBeatGrid": grid_valid,
            "type": label,
            "status": "UNVERIFIED_BOUNDARY"
        })

    return {
        "audioId": aid,
        "filename": grid["filename"],
        "duration": duration,
        "barCount": len(bars),
        "fourBeatBarPct": 100*sum(
            b["beatCount"] == 4 for b in bars
        )/len(bars),
        "bars": bars,
        "boundaries": boundaries,
        "status": "RESEARCH_ONLY"
    }

results = []

for grid in grids:
    if Path(grid["filename"]).suffix.lower() != ".mp3":
        continue

    r = analyze(grid)
    results.append(r)

    print("\n=====", r["filename"], "=====")

    print("Bars:", r["barCount"])
    print("Four-beat bars:",
          round(r["fourBeatBarPct"], 2))

    for b in r["boundaries"]:
        print(
            f"{b['seconds']:7.2f}s",
            "| Bar:", b["barIndex"],
            "|", b["type"],
            "| Novelty:", round(b["novelty"], 3),
            "| Energy:",
            f"{b['energyChangeDb']:+.2f}dB",
            "| Grid:",
            "PASS" if b["localFourBeatGrid"]
            else "REVIEW"
        )

all_boundaries = [
    b for r in results
    for b in r["boundaries"]
]

output = BASE / "phrase_intelligence.json"

output.write_text(json.dumps({
    "version": "9.5a",
    "status": "RESEARCH_ONLY",
    "tracks": results
}, indent=2, allow_nan=False))

print("\n===== STRUCTURE ANALYSIS SUMMARY =====")
print("Tracks:", len(results))
print("Detected boundaries:", len(all_boundaries))

print("Locally valid grids:", sum(
    b["localFourBeatGrid"]
    for b in all_boundaries
))

print("Boundary types:", dict(Counter(
    b["type"] for b in all_boundaries
)))

print("Saved:", output)
print("Production modified: NO")
