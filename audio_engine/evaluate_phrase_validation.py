import json
import hashlib
from pathlib import Path
from statistics import mean

BASE = Path("research/audio/beat_research")
PREVIEWS = Path("research/audio/previews/phrase_validation")

source = BASE / "phrase_validation_key.json"
data = json.loads(source.read_text())

ratings = dict(zip(
    [f"Phrase_{i:02d}" for i in range(1, 13)],
    [1,1,5,5,5,1,5,5,5,5,1,1]
))

results = []

assert len(data["previews"]) == 12

print("===== UNBLINDED PHRASE RESULTS =====")

for row in data["previews"]:
    path = PREVIEWS / row["file"]

    assert hashlib.sha256(
        path.read_bytes()
    ).hexdigest() == row["sha256"]

    rating = ratings[path.stem]

    result = {
        **row,
        "rating": rating
    }

    results.append(result)

    print(
        "\n", row["file"],
        "| Rating:", rating,
        "|", row["group"]
    )

    print(
        row["filename"],
        "| Timestamp:", row["seconds"],
        "| Type:", row["type"]
    )

assert len({
    r["file"] for r in results
}) == 12

detected = [
    r for r in results
    if r["group"] == "DETECTED"
]

controls = [
    r for r in results
    if r["group"] == "CONTROL"
]

assert len(detected) == 8
assert len(controls) == 4

detected_mean = mean(
    r["rating"] for r in detected
)

control_mean = mean(
    r["rating"] for r in controls
)

strong_detected = sum(
    r["rating"] >= 4 for r in detected
)

strong_controls = sum(
    r["rating"] >= 4 for r in controls
)

gap = detected_mean-control_mean

gates = {
    "detectedMeanAtLeast3_5":
        detected_mean >= 3.5,

    "strongDetectedAtLeast6":
        strong_detected >= 6,

    "controlMeanAtMost2_5":
        control_mean <= 2.5,

    "ratingGapAtLeast1":
        gap >= 1
}

print("\n===== DETECTION PERFORMANCE =====")

print("Detected mean:", detected_mean)
print("Control mean:", control_mean)
print("Rating gap:", gap)

print(
    "Strong detected boundaries:",
    strong_detected, "/ 8"
)

print(
    "Strong control boundaries:",
    strong_controls, "/ 4"
)

print(
    "Selected boundary confirmation rate:",
    f"{strong_detected/8*100:.1f}%"
)

print("\n===== RESULTS BY BOUNDARY TYPE =====")

for label in sorted({
    r["type"] for r in results
}):
    group = [
        r for r in results
        if r["type"] == label
    ]

    print(
        label,
        "| N:", len(group),
        "| Average:",
        round(mean(r["rating"] for r in group), 3)
    )

print("\n===== MISSED OR WEAK DETECTIONS =====")

for r in detected:
    if r["rating"] < 4:
        print(
            r["filename"],
            "| Timestamp:", r["seconds"],
            "| Novelty:", r["novelty"],
            "| Rating:", r["rating"]
        )

print("\n===== VALIDATION GATES =====")

for name, passed in gates.items():
    print(name, "|", "PASS" if passed else "FAIL")

decision = (
    "PASS_INITIAL_STRUCTURE_GATE"
    if all(gates.values())
    else "REVIEW_STRUCTURE_DETECTOR"
)

output = BASE / "phrase_validation_evaluation.json"

output.write_text(json.dumps({
    "version": "9.5c",
    "status": "RESEARCH_ONLY",
    "decision": decision,
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "detectedMean": detected_mean,
    "controlMean": control_mean,
    "ratingGap": gap,
    "strongDetected": strong_detected,
    "strongControls": strong_controls,
    "gates": gates,
    "results": results
}, indent=2, allow_nan=False))

print("\n===== FINAL DECISION =====")
print(decision)
print("Gates passed:", sum(gates.values()), "/ 4")
print("Audio fingerprints: 12/12 verified")
print("Saved:", output)
print("Production modified: NO")
