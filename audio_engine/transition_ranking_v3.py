import json
import hashlib
from pathlib import Path
from collections import Counter

import numpy as np

BASE = Path("research/audio/beat_research")

source = BASE / "transition_dynamics.json"
data = json.loads(source.read_text())

WEIGHTS = {
    "beat": .25,
    "harmony": .20,
    "vocals": .20,
    "energy": .10,
    "rhythmBalance": .10,
    "cue": .10,
    "stretch": .05
}

assert abs(sum(WEIGHTS.values())-1) < 1e-9

def clip(x):
    return float(np.clip(x, 0, 1))

def gaussian(value, tolerance):
    return float(np.exp(
        -.5*(value/tolerance)**2
    ))

def candidate_id(c):
    identity = [
        c["outgoingAudioId"],
        c["incomingAudioId"],
        c["outgoingStart"],
        c["outgoingEnd"],
        c["incomingStart"],
        c["incomingEnd"]
    ]

    return hashlib.sha256(
        json.dumps(identity).encode()
    ).hexdigest()[:20]

results = []

for c in data["candidates"]:
    beat = (
        .7*gaussian(c["beatDriftP95Ms"], 35)
        + .3*gaussian(c["beatDriftMaxMs"], 70)
    )

    stretch = gaussian(c["stretchPct"], 4)

    cue = clip(c["meanCueScore"])

    chroma = c["localChromaSimilarity"]

    if chroma is None:
        chroma = .5

    key_bonus = {
        "SAME_KEY": 1.,
        "RELATIVE_KEY": .95,
        "ADJACENT_KEY": .90,
        "OTHER": .50,
        None: .50
    }[c["camelotCompatibility"]]

    harmony = .85*clip(chroma) + .15*key_bonus

    collision = c["smoothVocalCollisionPct"]

    vocals = clip(1-collision/100)

    energy = (
        .8*gaussian(c["energyDifferenceDb"], 4)
        + .2*gaussian(
            min(c["predictedEnergyDipP10Db"], 0),
            6
        )
    )

    rhythm_balance = (
        .6*gaussian(c["drumDifferenceDb"], 8)
        + .4*gaussian(c["bassDifferenceDb"], 8)
    )

    components = {
        "beat": beat,
        "harmony": harmony,
        "vocals": vocals,
        "energy": energy,
        "rhythmBalance": rhythm_balance,
        "cue": cue,
        "stretch": stretch
    }

    score = 100*sum(
        WEIGHTS[k]*components[k]
        for k in WEIGHTS
    )

    baseline = 100*(
        .65*beat
        + .20*stretch
        + .15*cue
    )

    strategy = (
        "VOCAL_HANDOFF_EXPERIMENT"
        if collision > 25
        else "SMOOTH"
    )

    results.append({
        **c,
        "candidateId": candidate_id(c),
        "v3Score": float(score),
        "baselineScore": float(baseline),
        "scoreComponents": components,
        "suggestedStrategy": strategy,
        "rankingStatus": "RESEARCH_ONLY"
    })

assert len(results) == len(data["candidates"])
assert len({
    r["candidateId"] for r in results
}) == len(results)

baseline_order = sorted(
    results,
    key=lambda r: (
        -r["baselineScore"],
        r["candidateId"]
    )
)

for i, r in enumerate(baseline_order, 1):
    r["baselineRank"] = i

results.sort(key=lambda r: (
    -r["v3Score"],
    r["candidateId"]
))

for i, r in enumerate(results, 1):
    r["v3Rank"] = i

def pair_key(r):
    return (
        r["outgoingAudioId"],
        r["incomingAudioId"]
    )

def original_pair(r):
    names = [
        r["outgoing"],
        r["incoming"]
    ]

    return (
        any(n.startswith("Niva -") for n in names)
        and any(n.startswith("VØRM -") for n in names)
    )

# Best candidate for each directional pair.
best_by_pair = {}

for r in results:
    best_by_pair.setdefault(pair_key(r), r)

diverse = list(best_by_pair.values())

def show(r):
    print(
        f"#{r['v3Rank']:03d}"
        f" | V3 {r['v3Score']:.2f}"
        f" | Baseline #{r['baselineRank']}"
        f" | {r['outgoing']}"
        f" -> {r['incoming']}"
    )

    print(
        f"    A {r['outgoingStart']:.2f}"
        f"-{r['outgoingEnd']:.2f}s"
        f" | B {r['incomingStart']:.2f}"
        f"-{r['incomingEnd']:.2f}s"
        f" | Bars {r['outgoingBars']}"
        f"/{r['incomingBars']}"
        f" | Stretch {r['stretchPct']:.2f}%"
    )

    print(
        f"    Drift {r['beatDriftP95Ms']:.1f}ms"
        f" | Vocal collision "
        f"{r['smoothVocalCollisionPct']:.1f}%"
        f" | Energy {r['energyDifferenceDb']:+.2f}dB"
        f" | Strategy {r['suggestedStrategy']}"
    )

print("\n===== TOP 10 OVERALL =====")

for r in results[:10]:
    show(r)

print("\n===== TOP 10 DISTINCT PAIRINGS =====")

for r in diverse[:10]:
    show(r)

print("\n===== HALF/DOUBLE-TIME LEADERS =====")

adjusted = [
    r for r in diverse
    if r["subdivision"] != 1
]

for r in adjusted[:5]:
    show(r)

# Select new song combinations for listening.
# Keep the original two-song pair as a regression
# benchmark, not as the primary evaluation set.
selected = []
used = set()

def select(r, reason):
    if r["candidateId"] in used:
        return

    used.add(r["candidateId"])

    selected.append({
        "reason": reason,
        "candidate": r
    })

new_pairs = [
    r for r in diverse
    if not original_pair(r)
]

for r in new_pairs[:5]:
    select(r, "TOP_NEW_PAIR")

for r in adjusted[:3]:
    select(r, "SUBDIVISION_TEST")

high_collision = [
    r for r in results
    if r["smoothVocalCollisionPct"] > 25
]

collision_pairs = set()

for r in high_collision:
    key = pair_key(r)

    if key in collision_pairs:
        continue

    collision_pairs.add(key)
    select(r, "VOCAL_HANDOFF_TEST")

    if len(collision_pairs) >= 2:
        break

regression = [
    r for r in diverse
    if original_pair(r)
]

if regression:
    select(regression[0], "ORIGINAL_PAIR_REGRESSION")

# Add rhythm-only challengers for the same pairs.
for entry in list(selected):
    r = entry["candidate"]

    challenger = next(
        b for b in baseline_order
        if pair_key(b) == pair_key(r)
    )

    select(challenger, "RHYTHM_ONLY_COMPARATOR")

output = BASE / "transition_ranking_v3.json"

output.write_text(json.dumps({
    "version": "9.3f.1",
    "status": "RESEARCH_ONLY",
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "weights": WEIGHTS,
    "candidates": results,
    "bestByPair": diverse,
    "listeningSelection": selected
}, indent=2, allow_nan=False))

top_v3 = {
    r["candidateId"] for r in results[:20]
}

top_baseline = {
    r["candidateId"]
    for r in baseline_order[:20]
}

print("\n===== RANKING SUMMARY =====")
print("Candidates:", len(results))
print("Unique directional pairs:", len(diverse))
print("Top 20 overlap with baseline:",
      len(top_v3 & top_baseline))

print("Best V3 score:",
      round(results[0]["v3Score"], 3))

print("Median V3 score:", round(float(
    np.median([r["v3Score"] for r in results])
), 3))

print("Listening candidates:", len(selected))

print("Listening selection breakdown:",
      dict(Counter(
          r["reason"] for r in selected
      )))

print("Saved:", output)
print("Production modified: NO")
