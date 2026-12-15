import json
import hashlib
from pathlib import Path
from collections import defaultdict, Counter
from statistics import mean

BASE = Path("research/audio/beat_research")

def load(name):
    return json.loads((BASE / name).read_text())

ranking = load("structure_ranking.json")

evidence = defaultdict(list)
candidates = {}

for c in ranking["candidates"]:
    candidates[c["candidateId"]] = c

def record(candidate, technique, rating, experiment):
    cid = candidate["candidateId"]

    assert 1 <= rating <= 5

    candidates.setdefault(cid, candidate)

    evidence[(cid, technique)].append({
        "rating": rating,
        "experiment": experiment
    })

# Import previous blind listening evidence.

v3 = load("automix_v3_evaluation.json")

for row in v3["results"]:
    record(
        row["candidate"],
        "SMOOTH",
        row["rating"],
        "V9.3F"
    )

v4 = load("automix_v4_evaluation.json")

for row in v4["results"]:
    cid = row["candidateId"]

    if cid in candidates:
        record(
            candidates[cid],
            row["technique"],
            row["rating"],
            "V9.4B"
        )

technique = load(
    "automix_v4_validation_evaluation.json"
)

for row in technique["results"]:
    record(
        row["candidate"],
        row["technique"],
        row["rating"],
        "V9.4D"
    )

structure = load(
    "structure_validation_evaluation.json"
)

for row in structure["results"]:
    record(
        row["candidate"],
        row["technique"],
        row["rating"],
        "V9.6C"
    )

options = []

for cid, c in candidates.items():

    if c.get("individualBarValidation") != "PASS":
        continue

    for technique in ["SMOOTH", "BASS_SWAP"]:

        observations = evidence.get(
            (cid, technique), []
        )

        ratings = [
            r["rating"] for r in observations
        ]

        average = mean(ratings) if ratings else None

        if ratings:
            if min(ratings) >= 4:
                status = "LISTENER_APPROVED"

            elif max(ratings) <= 2:
                status = "LISTENER_REJECTED"

            elif min(ratings) <= 2:
                status = "INCONSISTENT"

            else:
                status = "LISTENER_REVIEWED"

        else:
            status = "UNTESTED"

        options.append({
            "candidateId": cid,
            "candidate": c,
            "technique": technique,
            "status": status,
            "ratingCount": len(ratings),
            "averageRating": average,
            "ratings": ratings,
            "evidence": observations,
            "technicalScore": c["v3Score"]
        })

# Group transitions by directional song pair.

pairs = defaultdict(list)

for row in options:
    c = row["candidate"]

    key = (
        c["outgoingAudioId"],
        c["incomingAudioId"]
    )

    pairs[key].append(row)

recommendations = []

for pair, rows in pairs.items():

    approved = [
        r for r in rows
        if r["status"] == "LISTENER_APPROVED"
    ]

    if approved:
        approved.sort(key=lambda r: (
            -r["averageRating"],
            -r["ratingCount"],
            -r["technicalScore"]
        ))

        selected = approved[0]
        policy = "PREFER_LISTENER_APPROVED"

    else:
        # Unvalidated bass swap is not the default.
        fallback = [
            r for r in rows
            if r["technique"] == "SMOOTH"
            and r["status"] not in {
                "LISTENER_REJECTED",
                "INCONSISTENT"
            }
        ]

        if not fallback:
            continue

        fallback.sort(key=lambda r: (
            r["status"] != "LISTENER_REVIEWED",
            -(r["averageRating"] or 0),
            -r["technicalScore"]
        ))

        selected = fallback[0]
        policy = "PREVIEW_REQUIRED"

    recommendations.append({
        **selected,
        "selectionPolicy": policy
    })

recommendations.sort(key=lambda r: (
    r["status"] != "LISTENER_APPROVED",
    -(r["averageRating"] or 0),
    -r["technicalScore"]
))

print("===== TRANSITION INTELLIGENCE =====")
print("Candidates:", len(candidates))
print("Technique options:", len(options))

print("Listening observations:", sum(
    len(v) for v in evidence.values()
))

print("Option statuses:", dict(Counter(
    r["status"] for r in options
)))

print("Directional recommendations:",
      len(recommendations))

print("\n===== LISTENER-APPROVED TRANSITIONS =====")

for row in recommendations:
    if row["status"] != "LISTENER_APPROVED":
        continue

    c = row["candidate"]

    print(
        "\n", c["outgoing"],
        "->", c["incoming"]
    )

    print(
        "Technique:", row["technique"],
        "| Ratings:", row["ratings"]
    )

    print(
        "Outgoing:",
        c["outgoingStart"],
        "->", c["outgoingEnd"]
    )

    print(
        "Incoming:",
        c["incomingStart"],
        "->", c["incomingEnd"]
    )

print("\n===== RECOMMENDATION COVERAGE =====")

print(dict(Counter(
    r["selectionPolicy"]
    for r in recommendations
)))

output = BASE / "transition_intelligence.json"

output.write_text(json.dumps({
    "version": "9.7a",
    "status": "RESEARCH_ONLY",
    "recommendations": recommendations,
    "options": options,
    "sourceHashes": {
        name: hashlib.sha256(
            (BASE / name).read_bytes()
        ).hexdigest()
        for name in [
            "structure_ranking.json",
            "automix_v3_evaluation.json",
            "automix_v4_evaluation.json",
            "automix_v4_validation_evaluation.json",
            "structure_validation_evaluation.json"
        ]
    }
}, indent=2, allow_nan=False))

print("\nSaved:", output)
print("Production modified: NO")
