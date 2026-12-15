import json
from pathlib import Path
from itertools import permutations

import numpy as np

BASE = Path("research/audio/beat_research")

data = json.loads(
    (BASE / "pretrained_beat_benchmark.json").read_text()
)

tracks = []

for row in data:
    if not row["filename"].lower().endswith(".mp3"):
        continue

    beats = np.asarray(row["beats"], dtype=float)
    downbeats = np.asarray(row["downbeats"], dtype=float)

    assert len(beats) >= 33
    assert np.isfinite(beats).all()
    assert np.all(np.diff(beats) > 0)

    intervals = np.diff(beats)

    span_bpm = (
        60 * (len(beats)-1) /
        (beats[-1]-beats[0])
    )

    windows = []

    for i in range(0, len(beats)-32, 16):
        section = beats[i:i+33]
        duration = section[-1] - section[0]

        bpm = 60 * 32 / duration

        expected = duration / 32

        deviations = np.abs(
            np.diff(section) - expected
        )

        p95 = float(
            np.percentile(deviations, 95) * 1000
        )

        windows.append({
            "start": float(section[0]),
            "end": float(section[-1]),
            "bpm": float(bpm),
            "intervalDeviationP95Ms": p95
        })

    local = np.array([
        w["bpm"] for w in windows
    ])

    median = float(np.median(local))

    stable = float(np.mean(
        np.abs(local / median - 1) <= .03
    ))

    hypotheses = [
        {
            "factor": factor,
            "bpm": median * factor
        }
        for factor in [.5, 1., 2.]
        if 55 <= median * factor <= 200
    ]

    track = {
        "audioId": row["audioId"],
        "filename": row["filename"],
        "spanBpm": float(span_bpm),
        "localMedianBpm": median,
        "localP05Bpm": float(np.percentile(local, 5)),
        "localP95Bpm": float(np.percentile(local, 95)),
        "stableWindowPct": stable * 100,
        "tempoHypotheses": hypotheses,
        "beatCount": len(beats),
        "downbeatCount": len(downbeats),
        "windows": windows,
        "status": (
            "STABLE" if stable >= .90
            else "VARIABLE_OR_UNCERTAIN"
        )
    }

    tracks.append(track)

    print("\n=====", row["filename"], "=====")
    print("Span BPM:", round(span_bpm, 2))
    print("Local median:", round(median, 2))
    print("Local range:",
          round(track["localP05Bpm"], 2),
          "-",
          round(track["localP95Bpm"], 2))
    print("Stable windows:", round(stable*100, 1), "%")
    print("Tempo hypotheses:", [
        round(h["bpm"], 2)
        for h in hypotheses
    ])
    print("Status:", track["status"])

pairs = []

for a, b in permutations(tracks, 2):
    options = []

    for ah in a["tempoHypotheses"]:
        for bh in b["tempoHypotheses"]:
            ratio = bh["bpm"] / ah["bpm"]

            error = abs(ratio - 1)

            options.append({
                "outgoingBpm": ah["bpm"],
                "incomingBpm": bh["bpm"],
                "outgoingFactor": ah["factor"],
                "incomingFactor": bh["factor"],
                "incomingTimeRatio": ratio,
                "stretchPct": error * 100,
                "subdivisionAdjusted": (
                    ah["factor"] != bh["factor"]
                )
            })

    if not options:
        continue

    best = min(options, key=lambda x: (
        x["stretchPct"],
        abs(np.log2(x["outgoingFactor"])) +
        abs(np.log2(x["incomingFactor"]))
    ))

    stable = (
        a["status"] == "STABLE"
        and b["status"] == "STABLE"
    )

    eligible = (
        best["stretchPct"] <= 6
        and stable
    )

    pairs.append({
        "outgoing": a["filename"],
        "incoming": b["filename"],
        "outgoingAudioId": a["audioId"],
        "incomingAudioId": b["audioId"],
        **best,
        "stableTracks": stable,
        "tempoEligible": eligible,
        "status": "RESEARCH_ONLY"
    })

pairs.sort(key=lambda p: (
    not p["tempoEligible"],
    p["stretchPct"]
))

print("\n===== TEMPO COMPATIBLE PAIRINGS =====")

for p in pairs:
    if not p["tempoEligible"]:
        continue

    print(
        f"{p['outgoing']} -> {p['incoming']}"
        f" | {p['outgoingBpm']:.2f}"
        f" / {p['incomingBpm']:.2f} BPM"
        f" | Stretch {p['stretchPct']:.2f}%"
        f" | Subdivision adjusted:"
        f" {p['subdivisionAdjusted']}"
    )

output = BASE / "tempo_intelligence.json"

output.write_text(json.dumps({
    "version": "9.3e.1",
    "tracks": tracks,
    "pairs": pairs,
    "status": "RESEARCH_ONLY"
}, indent=2, allow_nan=False))

print("\n===== TEMPO INTELLIGENCE COMPLETE =====")
print("Tracks:", len(tracks))
print("Directional pairs:", len(pairs))
print("Tempo eligible:", sum(
    p["tempoEligible"] for p in pairs
))
print("Subdivision-adjusted eligible:", sum(
    p["tempoEligible"] and p["subdivisionAdjusted"]
    for p in pairs
))
print("Saved:", output)
print("Production modified: NO")
