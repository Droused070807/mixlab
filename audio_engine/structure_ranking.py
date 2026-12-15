import json
import math
import hashlib
from pathlib import Path
from collections import Counter

BASE = Path("research/audio/beat_research")

def load(name):
    return json.loads((BASE / name).read_text())

phrases = load("phrase_intelligence.json")
ranking = load("transition_ranking_v3.json")
validation = load("phrase_validation_evaluation.json")

assert validation["decision"] == "PASS_INITIAL_STRUCTURE_GATE"

tracks = {
    t["audioId"]: t
    for t in phrases["tracks"]
}

WEIGHT = .25
TOLERANCE = .10

def validate_bars(track, start, end, expected):
    bars = [
        b for b in track["bars"]
        if b["start"] >= start-TOLERANCE
        and b["end"] <= end+TOLERANCE
    ]

    if len(bars) != expected:
        return False

    if not bars:
        return False

    if abs(bars[0]["start"]-start) > TOLERANCE:
        return False

    if abs(bars[-1]["end"]-end) > TOLERANCE:
        return False

    return (
        all(b["beatCount"] == 4 for b in bars)
        and all(
            b["index"] == a["index"]+1
            and abs(a["end"]-b["start"]) < TOLERANCE
            for a,b in zip(bars,bars[1:])
        )
    )

def boundary_score(track, seconds, role):
    boundaries = [
        b for b in track["boundaries"]
        if b["localFourBeatGrid"]
    ]

    best_score = 0.
    best = None

    for b in boundaries:
        distance = abs(b["seconds"]-seconds)

        if distance > 4:
            continue

        proximity = math.exp(
            -.5*(distance/1.5)**2
        )

        strength = min(1., b["novelty"]/2)

        if role == "EXIT":
            type_weight = {
                "ENERGY_FALL": 1.,
                "TEXTURE_CHANGE": .6,
                "ENERGY_RISE": .4
            }[b["type"]]
        else:
            type_weight = {
                "ENERGY_RISE": 1.,
                "TEXTURE_CHANGE": .6,
                "ENERGY_FALL": .4
            }[b["type"]]

        score = proximity * strength * type_weight

        if score > best_score:
            best_score = score
            best = {
                **b,
                "distanceSeconds": distance,
                "matchScore": score
            }

    return best_score, best

results = []
rejected = Counter()

for c in ranking["candidates"]:
    a = tracks[c["outgoingAudioId"]]
    b = tracks[c["incomingAudioId"]]

    if not validate_bars(
        a, c["outgoingStart"],
        c["outgoingEnd"], c["outgoingBars"]
    ):
        rejected["OUTGOING_BAR_GRID"] += 1
        continue

    if not validate_bars(
        b, c["incomingStart"],
        c["incomingEnd"], c["incomingBars"]
    ):
        rejected["INCOMING_BAR_GRID"] += 1
        continue

    exit_score, exit_boundary = boundary_score(
        a, c["outgoingEnd"], "EXIT"
    )

    entry_score, entry_boundary = boundary_score(
        b, c["incomingStart"], "ENTRY"
    )

    arrival_score, arrival_boundary = boundary_score(
        b, c["incomingEnd"], "ENTRY"
    )

    structure_score = (
        .45*exit_score
        + .20*entry_score
        + .35*arrival_score
    )

    score = (
        (1-WEIGHT)*c["v3Score"]
        + WEIGHT*100*structure_score
    )

    results.append({
        **c,
        "structureScore": 100*structure_score,
        "v6Score": score,
        "exitBoundary": exit_boundary,
        "entryBoundary": entry_boundary,
        "arrivalBoundary": arrival_boundary,
        "individualBarValidation": "PASS",
        "status": "RESEARCH_ONLY"
    })

assert results, "No valid transition candidates"

results.sort(
    key=lambda c: -c["v6Score"]
)

for i,c in enumerate(results,1):
    c["v6Rank"] = i

def pair(c):
    return (
        c["outgoingAudioId"],
        c["incomingAudioId"]
    )

baseline = {}
challenger = {}

for c in sorted(
    results, key=lambda c: -c["v3Score"]
):
    baseline.setdefault(pair(c),c)

for c in results:
    challenger.setdefault(pair(c),c)

comparisons = []

for p,new in challenger.items():
    old = baseline[p]

    if old["candidateId"] == new["candidateId"]:
        continue

    comparisons.append({
        "baseline": old,
        "challenger": new,
        "structureImprovement":
            new["structureScore"]
            - old["structureScore"]
    })

comparisons.sort(
    key=lambda r: -r["structureImprovement"]
)

print("===== STRUCTURE-AWARE RANKING =====")
print("Original candidates:", len(ranking["candidates"]))
print("Valid candidates:", len(results))
print("Rejected:", dict(rejected))
print("Directional pairs:", len(challenger))
print("Changed transition selections:", len(comparisons))

print("\n===== TOP 10 STRUCTURE-AWARE MIXES =====")

for c in results[:10]:
    print(
        "\nRank:", c["v6Rank"],
        "| Score:", round(c["v6Score"],2),
        "| Structure:", round(c["structureScore"],2)
    )

    print(c["outgoing"], "->", c["incoming"])

    print(
        "Outgoing:",
        c["outgoingStart"], "->", c["outgoingEnd"]
    )

    print(
        "Incoming:",
        c["incomingStart"], "->", c["incomingEnd"]
    )

    for label,key in [
        ("Exit","exitBoundary"),
        ("Entry","entryBoundary"),
        ("Arrival","arrivalBoundary")
    ]:
        boundary = c[key]

        if boundary:
            print(
                label,
                "|", boundary["type"],
                "| Distance:",
                round(boundary["distanceSeconds"],3)
            )

output = BASE / "structure_ranking.json"

output.write_text(json.dumps({
    "version": "9.6a",
    "status": "RESEARCH_ONLY",
    "structureWeight": WEIGHT,
    "rejected": dict(rejected),
    "sourceHashes": {
        name: hashlib.sha256(
            (BASE / name).read_bytes()
        ).hexdigest()
        for name in [
            "phrase_intelligence.json",
            "transition_ranking_v3.json",
            "phrase_validation_evaluation.json"
        ]
    },
    "candidates": results,
    "comparisons": comparisons
}, indent=2, allow_nan=False))

print("\n===== COMPLETE =====")
print("Saved:", output)
print("Production modified: NO")
