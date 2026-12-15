import json
import hashlib
from pathlib import Path
from collections import defaultdict
from statistics import mean

BASE = Path("research/audio/beat_research")
PREVIEWS = Path(
    "research/audio/previews/automix_v4_validation"
)

ratings = dict(zip(
    [f"Validation_{i:02d}" for i in range(1,13)],
    [3,3,2,4,3,4,2,3,3,4,2,4]
))

source = BASE / "automix_v4_validation_key.json"
data = json.loads(source.read_text())

assert len(data["renders"]) == 12

groups = defaultdict(dict)
results = []

for r in data["renders"]:
    name = Path(r["file"]).stem

    actual = hashlib.sha256(
        (PREVIEWS / r["file"]).read_bytes()
    ).hexdigest()

    assert actual == r["sha256"]

    row = {
        **r,
        "rating": ratings[name]
    }

    assert r["technique"] not in groups[r["pairId"]]

    groups[r["pairId"]][r["technique"]] = row
    results.append(row)

assert len({r["file"] for r in results}) == 12
assert len(groups) == 6

comparisons = []

print("===== MATCHED PAIR RESULTS =====")

for pid, rows in sorted(groups.items()):
    assert set(rows) == {"SMOOTH", "BASS_SWAP"}

    a = rows["SMOOTH"]
    b = rows["BASS_SWAP"]

    c = a["candidate"]

    assert c["candidateId"] == b["candidate"]["candidateId"]
    assert a["gain"] == b["gain"]

    delta = b["rating"] - a["rating"]

    comparison = {
        "pairId": pid,
        "candidate": c,
        "smoothRating": a["rating"],
        "bassSwapRating": b["rating"],
        "improvement": delta,
        "unheardCombination": a["unheardCombination"]
    }

    comparisons.append(comparison)

    print(
        f"\nPAIR {pid}:",
        c["outgoing"], "->", c["incoming"]
    )

    print(
        "Smooth:", a["rating"],
        "| Bass swap:", b["rating"],
        "| Improvement:", f"{delta:+d}"
    )

    print(
        "Bars:", c["outgoingBars"],
        "/", c["incomingBars"],
        "| Stretch:", round(c["stretchPct"], 2),
        "| Drum difference:",
        round(c["drumDifferenceDb"], 2),
        "| Bass difference:",
        round(c["bassDifferenceDb"], 2)
    )

deltas = [
    r["improvement"] for r in comparisons
]

smooth = [
    r["smoothRating"] for r in comparisons
]

bass = [
    r["bassSwapRating"] for r in comparisons
]

wins = sum(d > 0 for d in deltas)
ties = sum(d == 0 for d in deltas)
losses = sum(d < 0 for d in deltas)

improvement = mean(deltas)
good_rate = sum(v >= 4 for v in bass)/len(bass)

criteria = data["promotionCriteria"]

gates = {
    "minimumPairs":
        len(comparisons) >= criteria["minimumPairs"],

    "minimumBassSwapWins":
        wins >= criteria["minimumBassSwapWins"],

    "maximumBassSwapLosses":
        losses <= criteria["maximumBassSwapLosses"],

    "minimumMeanImprovement":
        improvement >= criteria["minimumMeanImprovement"],

    "minimumBassSwapGoodRate":
        good_rate >= criteria["minimumBassSwapGoodRate"]
}

passed = all(gates.values())

print("\n===== TECHNIQUE COMPARISON =====")

print("Smooth average:", round(mean(smooth), 3))
print("Bass swap average:", round(mean(bass), 3))

print("Bass swap wins:", wins)
print("Ties:", ties)
print("Bass swap losses:", losses)

print("Mean improvement:", round(improvement, 3))

print(
    "Bass swap good rate:",
    f"{good_rate*100:.1f}%"
)

print("\n===== PROMOTION GATES =====")

for name, status in gates.items():
    print(name, "|", "PASS" if status else "FAIL")

favorite = next(
    r for r in results
    if r["file"] == "Validation_10.wav"
)

print("\n===== FAVORITE =====")
print(favorite["candidate"]["outgoing"])
print("->", favorite["candidate"]["incoming"])
print("Technique:", favorite["technique"])
print("Rating:", favorite["rating"])

decision = (
    "PASS_RESEARCH_GATE"
    if passed
    else "REJECT_DEFAULT_PROMOTION"
)

output = BASE / "automix_v4_validation_evaluation.json"

output.write_text(json.dumps({
    "version": "9.4d",
    "status": "RESEARCH_ONLY",
    "decision": decision,
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "smoothAverage": mean(smooth),
    "bassSwapAverage": mean(bass),
    "wins": wins,
    "ties": ties,
    "losses": losses,
    "meanImprovement": improvement,
    "bassSwapGoodRate": good_rate,
    "gates": gates,
    "favorite": favorite,
    "comparisons": comparisons,
    "results": results
}, indent=2, allow_nan=False))

print("\n===== FINAL DECISION =====")
print(decision)
print("Gates passed:", sum(gates.values()), "/", len(gates))
print("Audio fingerprints: 12/12 verified")
print("Saved:", output)
print("Production modified: NO")
