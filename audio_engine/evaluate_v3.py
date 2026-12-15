import json
from pathlib import Path
from collections import defaultdict

import numpy as np

BASE = Path("research/audio/beat_research")

ratings = dict(zip(
    [f"Mix_{i:02d}" for i in range(1, 19)],
    [2,1,2,1,4,1,2,2,1,1,2,2,3,3,1,4,2,3]
))

data = json.loads(
    (BASE / "automix_v3_blind_key.json").read_text()
)

assert len(data["renders"]) == 18
assert not data["failures"]

results = []

for r in data["renders"]:
    name = Path(r["file"]).stem
    c = r["candidate"]

    results.append({
        "mix": name,
        "rating": ratings[name],
        "reason": r["reason"],
        "candidate": c,
        "metrics": r["metrics"]
    })

assert len({r["mix"] for r in results}) == 18

results.sort(key=lambda r: -r["rating"])

print("===== UNBLINDED RESULTS =====")

for r in results:
    c = r["candidate"]

    print(
        f"\n{r['mix']} | Rating {r['rating']}/5"
        f" | {r['reason']}"
    )

    print(c["outgoing"], "->", c["incoming"])

    print(
        f"V3 score: {c['v3Score']:.2f}"
        f" | Baseline: {c['baselineScore']:.2f}"
    )

    print(
        f"Bars: {c['outgoingBars']}"
        f"/{c['incomingBars']}"
        f" | Subdivision: {c['subdivision']}"
        f" | Stretch: {c['stretchPct']:.2f}%"
    )

    print(
        f"Chroma: {c['localChromaSimilarity']}"
        f" | Keys: {c['camelotCompatibility']}"
    )

    print(
        f"Vocal collision: "
        f"{c['smoothVocalCollisionPct']:.1f}%"
        f" | Energy: {c['energyDifferenceDb']:+.2f}dB"
    )

    print(
        "Overlap:",
        round(r["metrics"]["transitionSeconds"], 2),
        "seconds"
    )

print("\n===== RATING BY SELECTION REASON =====")

groups = defaultdict(list)

for r in results:
    groups[r["reason"]].append(r["rating"])

for name, values in groups.items():
    print(
        name,
        "| N:", len(values),
        "| Average:", round(np.mean(values), 3),
        "| Good:", sum(v >= 4 for v in values)
    )

print("\n===== RATING BY TRANSITION LENGTH =====")

groups = defaultdict(list)

for r in results:
    c = r["candidate"]
    groups[c["outgoingBars"]].append(r["rating"])

for bars, values in sorted(groups.items()):
    print(
        bars, "bars",
        "| N:", len(values),
        "| Average:", round(np.mean(values), 3)
    )

print("\n===== SUBDIVISION COMPARISON =====")

for adjusted in [False, True]:
    values = [
        r["rating"] for r in results
        if (r["candidate"]["subdivision"] != 1)
        == adjusted
    ]

    print(
        "Adjusted:", adjusted,
        "| N:", len(values),
        "| Average:",
        round(np.mean(values), 3) if values else None
    )

print("\n===== SCORE VS HUMAN RATING =====")

for key in ["v3Score", "baselineScore"]:
    x = [r["candidate"][key] for r in results]
    y = [r["rating"] for r in results]

    corr = (
        float(np.corrcoef(x, y)[0,1])
        if np.std(x) > 0 else None
    )

    print(key, "| Correlation:", corr)

print("\n===== MATCHED PAIR COMPARISONS =====")

pairs = defaultdict(list)

for r in results:
    c = r["candidate"]
    pairs[(
        c["outgoingAudioId"],
        c["incomingAudioId"]
    )].append(r)

for rows in pairs.values():
    if len(rows) < 2:
        continue

    c = rows[0]["candidate"]

    print("\n", c["outgoing"], "->", c["incoming"])

    for r in rows:
        print(
            r["mix"],
            "| Rating:", r["rating"],
            "| V3 rank:", r["candidate"]["v3Rank"],
            "| Baseline rank:",
            r["candidate"]["baselineRank"]
        )

output = BASE / "automix_v3_evaluation.json"

output.write_text(json.dumps({
    "version": "9.3f.3",
    "evaluation": "BLIND_HUMAN_LISTENING",
    "promotion": "REJECTED",
    "averageRating": float(np.mean(list(ratings.values()))),
    "goodOrBetter": 2,
    "seamless": 0,
    "favorite": "Mix_05",
    "notes": "wierd transitions that dont fit in together",
    "results": results
}, indent=2, allow_nan=False))

print("\nSaved:", output)
print("Production modified: NO")
