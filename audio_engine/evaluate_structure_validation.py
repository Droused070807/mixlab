import json
import hashlib
from pathlib import Path
from statistics import mean

BASE = Path("research/audio/beat_research")
PREVIEWS = Path(
    "research/audio/previews/structure_validation"
)

source = BASE / "structure_validation_key.json"
data = json.loads(source.read_text())

ratings = dict(zip(
    [f"Placement_{i:02d}" for i in range(1,13)],
    [2,1,3,1,1,3,2,3,4,3,4,5]
))

favorite = "Placement_12"
results = []
pairs = {}

assert len(data["renders"]) == 12

assert hashlib.sha256(
    (BASE / "structure_ranking.json").read_bytes()
).hexdigest() == data["sourceSha256"]

for row in data["renders"]:
    path = PREVIEWS / row["file"]

    assert hashlib.sha256(
        path.read_bytes()
    ).hexdigest() == row["sha256"]

    result = {
        **row,
        "rating": ratings[path.stem]
    }

    results.append(result)

    group = pairs.setdefault(row["pairId"], {})

    assert row["placement"] not in group

    group[row["placement"]] = result

assert len({r["file"] for r in results}) == 12
assert len(pairs) == 6

comparisons = []

print("===== HEAD-TO-HEAD RESULTS =====")

for pair_id, group in sorted(pairs.items()):
    old = group["BASELINE"]
    new = group["STRUCTURE"]

    a = old["candidate"]
    b = new["candidate"]

    assert a["outgoingAudioId"] == b["outgoingAudioId"]
    assert a["incomingAudioId"] == b["incomingAudioId"]
    assert a["candidateId"] != b["candidateId"]
    assert old["gain"] == new["gain"]
    assert old["technique"] == new["technique"]

    improvement = new["rating"] - old["rating"]

    outcome = (
        "WIN" if improvement > 0
        else "LOSS" if improvement < 0
        else "TIE"
    )

    comparisons.append({
        "pairId": pair_id,
        "baseline": old,
        "structure": new,
        "improvement": improvement,
        "outcome": outcome
    })

    print("\nPAIR", pair_id)
    print(a["outgoing"], "->", a["incoming"])

    for label, row in [
        ("BASELINE", old),
        ("STRUCTURE", new)
    ]:
        c = row["candidate"]

        print(
            label,
            "|", row["file"],
            "| Rating:", row["rating"],
            "| Bars:",
            c["outgoingBars"],
            "/", c["incomingBars"]
        )

        print(
            "  Outgoing:",
            c["outgoingStart"],
            "->", c["outgoingEnd"]
        )

        print(
            "  Incoming:",
            c["incomingStart"],
            "->", c["incomingEnd"]
        )

        print(
            "  Structure score:",
            round(c["structureScore"], 2)
        )

    print(
        "RESULT:", outcome,
        "| Improvement:", improvement
    )

wins = sum(
    r["outcome"] == "WIN"
    for r in comparisons
)

losses = sum(
    r["outcome"] == "LOSS"
    for r in comparisons
)

ties = len(comparisons)-wins-losses

baseline_mean = mean(
    r["baseline"]["rating"]
    for r in comparisons
)

structure_mean = mean(
    r["structure"]["rating"]
    for r in comparisons
)

improvement = mean(
    r["improvement"]
    for r in comparisons
)

good = sum(
    r["structure"]["rating"] >= 4
    for r in comparisons
)

criteria = data["promotionCriteria"]

gates = {
    "minimumPairs":
        len(comparisons) >= criteria["minimumPairs"],

    "minimumStructureWins":
        wins >= criteria["minimumStructureWins"],

    "maximumStructureLosses":
        losses <= criteria["maximumStructureLosses"],

    "minimumMeanImprovement":
        improvement >= criteria["minimumMeanImprovement"],

    "minimumGoodCount":
        good >= criteria["minimumGoodCount"]
}

favorite_row = next(
    r for r in results
    if Path(r["file"]).stem == favorite
)

print("\n===== PLACEMENT PERFORMANCE =====")

print("Baseline average:", round(baseline_mean,3))
print("Structure average:", round(structure_mean,3))
print("Mean improvement:", round(improvement,3))
print("Wins:", wins)
print("Ties:", ties)
print("Losses:", losses)
print("Structure good or better:", good, "/ 6")

print("\n===== FAVORITE TRANSITION =====")

print("File:", favorite_row["file"])
print("Placement:", favorite_row["placement"])
print("Rating:", favorite_row["rating"])

c = favorite_row["candidate"]

print(c["outgoing"], "->", c["incoming"])
print("Structure score:", c["structureScore"])
print("V3 score:", c["v3Score"])
print("V6 score:", c["v6Score"])

print("\n===== VALIDATION GATES =====")

for name, passed in gates.items():
    print(name, "|", "PASS" if passed else "FAIL")

decision = (
    "PASS_STRUCTURE_PLACEMENT_GATE"
    if all(gates.values())
    else "REJECT_DEFAULT_PROMOTION"
)

output = BASE / "structure_validation_evaluation.json"

output.write_text(json.dumps({
    "version": "9.6c",
    "status": "RESEARCH_ONLY",
    "decision": decision,
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "baselineAverage": baseline_mean,
    "structureAverage": structure_mean,
    "meanImprovement": improvement,
    "wins": wins,
    "ties": ties,
    "losses": losses,
    "structureGoodCount": good,
    "favorite": favorite_row,
    "gates": gates,
    "comparisons": comparisons,
    "results": results
}, indent=2, allow_nan=False))

print("\n===== FINAL DECISION =====")
print(decision)
print("Gates passed:", sum(gates.values()), "/", len(gates))
print("Audio fingerprints: 12/12 verified")
print("Saved:", output)
print("Production modified: NO")
