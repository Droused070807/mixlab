import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/audio/beat_research"
PREVIEWS = ROOT / "research/audio/previews"

ratings = {
    "01": {"rating": "Okay", "comparison": "Worse"},
    "02": {"rating": "Okay", "comparison": "Worse"},
    "03": {"rating": "Good", "comparison": "Same"},
    "04": {"rating": "Good", "comparison": "Better"},
    "05": {"rating": "Okay", "comparison": "Worse"}
}

(PREVIEWS / "automix_v2/listening_results.json").write_text(
    json.dumps({
        "version": "9.3c",
        "ratings": ratings,
        "favorite": "04",
        "good_or_better": 2,
        "seamless": 0,
        "total": 5,
        "promotion": "REJECTED"
    }, indent=2)
)

data = json.loads(
    (BASE / "stem_analysis.json").read_text()
)

def compatibility(db_difference, tolerance):
    return math.exp(
        -0.5 * (db_difference / tolerance) ** 2
    )

def vocal_overlap(row):
    a = row["outgoingFeatures"]
    b = row["incomingFeatures"]

    av = np.asarray(
        a["stems"]["vocals"]["frameRms"]
    )

    bv = np.asarray(
        b["stems"]["vocals"]["frameRms"]
    )

    n = max(len(av), len(bv))

    x = np.linspace(0, 1, n)

    av = np.interp(
        x, np.linspace(0, 1, len(av)), av
    )

    bv = np.interp(
        x, np.linspace(0, 1, len(bv)), bv
    )

    ga = np.cos(x * np.pi / 2)
    gb = np.sin(x * np.pi / 2)

    active_a = (
        av * ga > a["originalRms"] * .10
    )

    active_b = (
        bv * gb > b["originalRms"] * .10
    )

    return float(np.mean(active_a & active_b))

results = []

for row in data["transitions"]:
    c = row["candidate"]

    drum = compatibility(
        row["drumDifferenceDb"], 8.0
    )

    energy = compatibility(
        row["energyDifferenceDb"], 6.0
    )

    a_bass = row["outgoingFeatures"]["stems"]["bass"]["rms"]
    b_bass = row["incomingFeatures"]["stems"]["bass"]["rms"]

    bass_db = 20 * math.log10(
        max(b_bass, 1e-10) /
        max(a_bass, 1e-10)
    )

    bass = compatibility(bass_db, 8.0)

    collision = vocal_overlap(row)

    components = {
        "original": c["score"] / 100,
        "drums": drum,
        "energy": energy,
        "bass": bass,
        "vocals": 1 - collision
    }

    weights = {
        "original": .55,
        "drums": .20,
        "energy": .10,
        "bass": .05,
        "vocals": .10
    }

    score = 100 * sum(
        components[k] * weights[k]
        for k in weights
    )

    results.append({
        "originalRank": row["rank"],
        "originalScore": c["score"],
        "challengerScore": round(score, 3),
        "drumDifferenceDb": row["drumDifferenceDb"],
        "energyDifferenceDb": row["energyDifferenceDb"],
        "bassDifferenceDb": bass_db,
        "estimatedVocalOverlapPct": collision * 100,
        "components": components,
        "candidate": c,
        "status": "EXPERIMENTAL"
    })

results.sort(
    key=lambda r: r["challengerScore"],
    reverse=True
)

print("\n===== CHALLENGER RANKING =====")

for rank, r in enumerate(results, 1):
    r["challengerRank"] = rank

    if rank <= 15:
        print(
            f"#{rank:02d}"
            f" | Previous #{r['originalRank']:02d}"
            f" | V1 {r['originalScore']:.2f}"
            f" | V2 {r['challengerScore']:.2f}"
            f" | Drums {r['drumDifferenceDb']:+.2f} dB"
            f" | Energy {r['energyDifferenceDb']:+.2f} dB"
            f" | Vocals {r['estimatedVocalOverlapPct']:.1f}%"
        )

output = BASE / "transition_ranking_v2.json"

output.write_text(json.dumps({
    "version": "9.3d.1",
    "status": "RESEARCH_ONLY",
    "weights": weights,
    "results": results
}, indent=2, allow_nan=False))

print("\n===== ORIGINAL TOP FIVE =====")

for r in sorted(
    results, key=lambda x: x["originalRank"]
)[:5]:
    print(
        f"Original #{r['originalRank']}"
        f" -> Challenger #{r['challengerRank']}"
    )

print("\n===== COMPLETE =====")
print("Candidates ranked:", len(results))
print("Saved:", output)
print("Production modified: NO")
