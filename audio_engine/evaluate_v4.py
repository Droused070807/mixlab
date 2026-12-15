import json
from pathlib import Path
from collections import defaultdict
from statistics import mean
import hashlib

BASE = Path("research/audio/beat_research")
PREVIEWS = Path(
    "research/audio/previews/automix_v4_techniques"
)

ratings = dict(zip(
    [f"Test_{i:02d}" for i in range(1,16)],
    [4,4,3,3,5,2,2,2,5,3,5,4,5,3,1]
))

key = json.loads(
    (BASE / "automix_v4_technique_key.json").read_text()
)

assert len(key["renders"]) == 15

results = []

for r in key["renders"]:
    name = Path(r["file"]).stem

    actual_hash = hashlib.sha256(
        (PREVIEWS / r["file"]).read_bytes()
    ).hexdigest()

    assert actual_hash == r["sha256"]

    results.append({
        **r,
        "test": name,
        "rating": ratings[name]
    })

assert len({r["test"] for r in results}) == 15

print("===== UNBLINDED RESULTS =====")

for r in sorted(
    results,
    key=lambda r: -r["rating"]
):
    print(
        r["test"],
        "| Rating:", r["rating"],
        "| Original:", r["originalMix"],
        "| Technique:", r["technique"]
    )

techniques = defaultdict(list)
pairs = defaultdict(list)

for r in results:
    techniques[r["technique"]].append(r)
    pairs[r["originalMix"]].append(r)

print("\n===== TECHNIQUE LEADERBOARD =====")

leaderboard = []

for technique, rows in techniques.items():
    values = [r["rating"] for r in rows]

    assert len(values) == 3

    entry = {
        "technique": technique,
        "averageRating": mean(values),
        "goodOrBetter": sum(v >= 4 for v in values),
        "seamless": sum(v == 5 for v in values),
        "ratings": values
    }

    leaderboard.append(entry)

leaderboard.sort(
    key=lambda r: -r["averageRating"]
)

for r in leaderboard:
    print(
        r["technique"],
        "| Average:", round(r["averageRating"], 3),
        "| Good:", r["goodOrBetter"],
        "| Seamless:", r["seamless"]
    )

print("\n===== CONTROLLED COMPARISONS =====")

original_ratings = {
    "Mix_05": 4,
    "Mix_16": 4,
    "Mix_09": 1
}

comparisons = []

for name, rows in sorted(pairs.items()):
    assert len(rows) == 5

    control = next(
        r for r in rows
        if r["technique"] == "SMOOTH"
    )

    print(
        "\n", name,
        "| V3 rating:", original_ratings[name],
        "| V4 smooth control:", control["rating"]
    )

    for r in sorted(
        rows,
        key=lambda r: -r["rating"]
    ):
        delta = r["rating"] - control["rating"]

        print(
            r["technique"],
            "| Rating:", r["rating"],
            "| vs control:", f"{delta:+d}"
        )

        comparisons.append({
            "originalMix": name,
            "technique": r["technique"],
            "rating": r["rating"],
            "controlRating": control["rating"],
            "improvement": delta
        })

print("\n===== TECHNIQUE VS SMOOTH =====")

for technique in techniques:
    if technique == "SMOOTH":
        continue

    rows = [
        r for r in comparisons
        if r["technique"] == technique
    ]

    deltas = [r["improvement"] for r in rows]

    print(
        technique,
        "| Mean improvement:", round(mean(deltas),3),
        "| Wins:", sum(d > 0 for d in deltas),
        "| Ties:", sum(d == 0 for d in deltas),
        "| Losses:", sum(d < 0 for d in deltas)
    )

favorite = next(
    r for r in results
    if r["test"] == "Test_09"
)

print("\n===== FAVORITE =====")
print("Original:", favorite["originalMix"])
print("Technique:", favorite["technique"])
print("Rating:", favorite["rating"])

output = BASE / "automix_v4_evaluation.json"

output.write_text(json.dumps({
    "version": "9.4b",
    "status": "RESEARCH_ONLY",
    "promotion": "PENDING_VALIDATION",
    "averageRating": mean(ratings.values()),
    "goodOrBetter": sum(
        v >= 4 for v in ratings.values()
    ),
    "seamless": sum(
        v == 5 for v in ratings.values()
    ),
    "favorite": favorite,
    "leaderboard": leaderboard,
    "comparisons": comparisons,
    "results": results
}, indent=2, allow_nan=False))

print("\n===== EVALUATION COMPLETE =====")
print("Audio fingerprints: 15/15 verified")
print("Saved:", output)
print("Production modified: NO")
