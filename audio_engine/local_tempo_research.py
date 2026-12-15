import json
from pathlib import Path
from itertools import permutations

import numpy as np

BASE = Path("research/audio/beat_research")

data = json.loads(
    (BASE / "pretrained_beat_benchmark.json").read_text()
)

cues = json.loads(
    (BASE / "aligned_cues.json").read_text()
)

cue_map = {r["audioId"]: r for r in cues}

MAX_STRETCH = .06
MAX_P95_MS = 45
MAX_DRIFT_MS = 80

library = {}

def local_grid(beats, start, end):
    grid = beats[
        (beats >= start - .025) &
        (beats <= end + .025)
    ]

    if len(grid) < 9:
        return None

    if abs(grid[0] - start) > .025:
        return None

    if abs(grid[-1] - end) > .025:
        return None

    intervals = np.diff(grid)
    period = (grid[-1] - grid[0]) / (len(grid)-1)

    expected = (
        grid[0] + np.arange(len(grid)) * period
    )

    p95 = float(np.percentile(
        abs(intervals-period), 95
    ) * 1000)

    drift = float(np.max(
        abs(grid-expected)
    ) * 1000)

    return {
        "start": float(grid[0]),
        "end": float(grid[-1]),
        "bpm": float(60/period),
        "beatIntervals": len(grid)-1,
        "p95IntervalErrorMs": p95,
        "maxGridDriftMs": drift,
        "stable": (
            p95 <= MAX_P95_MS
            and drift <= MAX_DRIFT_MS
        ),
        "beats": grid.tolist()
    }

for row in data:
    if not row["filename"].endswith(".mp3"):
        continue

    aid = row["audioId"]

    beats = np.asarray(row["beats"])
    downbeats = np.asarray(row["downbeats"])

    cue_data = cue_map[aid]
    duration = cue_data["duration"]

    outgoing = []
    incoming = []

    for cue in cue_data["cues"]:
        if not cue["eligible"]:
            continue

        i = int(cue["barIndex"])
        t = float(downbeats[i])

        for bars in [4, 8, 16]:
            options = []

            if i >= bars and t >= duration*.5:
                options.append((
                    outgoing,
                    downbeats[i-bars],
                    t
                ))

            if i+bars < len(downbeats) and t <= duration*.35:
                options.append((
                    incoming,
                    t,
                    downbeats[i+bars]
                ))

            for dest, start, end in options:
                if not 0 <= start < end <= duration:
                    continue

                grid = local_grid(beats, start, end)

                if grid is None or not grid["stable"]:
                    continue

                if grid["beatIntervals"] != bars*4:
                    continue

                dest.append({
                    **grid,
                    "bars": bars,
                    "cueScore": cue["modelScore"]
                })

    library[aid] = {
        "filename": row["filename"],
        "outgoing": outgoing,
        "incoming": incoming
    }

    print(
        f"{row['filename']}"
        f" | Outgoing windows: {len(outgoing)}"
        f" | Incoming windows: {len(incoming)}"
    )

results = []

for aid, bid in permutations(library, 2):
    a = library[aid]
    b = library[bid]

    for aw in a["outgoing"]:
        for bw in b["incoming"]:

            ac = aw["beatIntervals"]
            bc = bw["beatIntervals"]

            subdivision = bc/ac

            if subdivision not in [.5, 1., 2.]:
                continue

            ad = aw["end"] - aw["start"]
            bd = bw["end"] - bw["start"]

            ratio = ad/bd

            if abs(ratio-1) > MAX_STRETCH:
                continue

            ag = np.asarray(aw["beats"])
            bg = np.asarray(bw["beats"])

            ag = ag-ag[0]
            bg = (bg-bg[0])*ratio

            if subdivision == 2:
                bg = bg[::2]
            elif subdivision == .5:
                ag = ag[::2]

            if len(ag) != len(bg):
                continue

            error = abs(ag-bg)*1000

            p95 = float(np.percentile(error, 95))
            maximum = float(np.max(error))

            if p95 > 50 or maximum > 100:
                continue

            results.append({
                "outgoing": a["filename"],
                "incoming": b["filename"],
                "outgoingAudioId": aid,
                "incomingAudioId": bid,
                "outgoingStart": aw["start"],
                "outgoingEnd": aw["end"],
                "incomingStart": bw["start"],
                "incomingEnd": bw["end"],
                "outgoingBpm": aw["bpm"],
                "incomingBpm": bw["bpm"],
                "outgoingBars": aw["bars"],
                "incomingBars": bw["bars"],
                "incomingTimeRatio": ratio,
                "stretchPct": abs(ratio-1)*100,
                "subdivision": subdivision,
                "beatDriftP95Ms": p95,
                "beatDriftMaxMs": maximum,
                "meanCueScore": (
                    aw["cueScore"]+bw["cueScore"]
                )/2,
                "status": "RESEARCH_ONLY"
            })

results.sort(key=lambda r: (
    r["beatDriftP95Ms"],
    r["stretchPct"],
    -r["meanCueScore"]
))

pairs = {
    (r["outgoingAudioId"], r["incomingAudioId"])
    for r in results
}

adjusted = [
    r for r in results
    if r["subdivision"] != 1
]

adjusted_pairs = {
    (r["outgoingAudioId"], r["incomingAudioId"])
    for r in adjusted
}

print("\n===== BEST LOCAL TRANSITIONS =====")

for i, r in enumerate(results[:15], 1):
    print(
        f"#{i:02d} | {r['outgoing']}"
        f" -> {r['incoming']}"
        f" | Bars {r['outgoingBars']}"
        f"/{r['incomingBars']}"
        f" | Stretch {r['stretchPct']:.2f}%"
        f" | Drift {r['beatDriftP95Ms']:.1f}ms"
    )

print("\n===== HALF/DOUBLE-TIME EXAMPLES =====")

for r in adjusted[:10]:
    print(
        f"{r['outgoing']} -> {r['incoming']}"
        f" | {r['outgoingBpm']:.2f}"
        f"/{r['incomingBpm']:.2f} BPM"
        f" | Stretch {r['stretchPct']:.2f}%"
    )

output = BASE / "local_tempo_candidates.json"

output.write_text(json.dumps({
    "version": "9.3e.2",
    "status": "RESEARCH_ONLY",
    "candidates": results
}, indent=2, allow_nan=False))

print("\n===== LOCAL TEMPO RESEARCH COMPLETE =====")
print("Tracks:", len(library))
print("Valid transition windows:", len(results))
print("Unique directional pairs:", len(pairs))
print("Subdivision-adjusted windows:", len(adjusted))
print("Subdivision-adjusted pairs:", len(adjusted_pairs))
print("Saved:", output)
print("Production modified: NO")
