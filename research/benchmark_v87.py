import sys
import json
import time
import urllib.request
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import duckdb
from backend.style_similarity import style_similarity, style_rank

db = duckdb.connect(
    str(ROOT / "research/data/mixlab_v87.duckdb"),
    read_only=True
)

BASE = "http://127.0.0.1:8877/api/"

QUERIES = [
    "rihanna dont stop the music",
    "drake passionfruit",
    "avicii levels",
    "playboi carti foreign",
    "drake one dance",
    "post malone circles",
    "travis scott fein"
]

def request(endpoint, params):
    url = BASE + endpoint + "?" + urllib.parse.urlencode(params)

    with urllib.request.urlopen(url, timeout=120) as response:
        return json.load(response)


def features(track_id):
    cursor = db.execute(
        "SELECT * FROM tracks WHERE track_id = ?",
        [track_id]
    )

    row = cursor.fetchone()

    if row is None:
        return None

    return dict(zip(
        [c[0] for c in cursor.description], row
    ))


report = []

for query in QUERIES:
    start = time.perf_counter()

    print("\n" + "=" * 65)
    print("SEARCH:", query)

    results = request("search", {
        "q": query,
        "limit": 5
    })["tracks"]

    if not results:
        print("No catalog match")
        continue

    seed = results[0]
    source = features(seed["spotifyId"])

    if not source:
        print("Source features unavailable")
        continue

    print("SELECTED:", seed["name"])
    print("BPM:", seed["bpm"], "| KEY:", seed["key"])

    data = request("recommend", {
        "id": seed["spotifyId"],
        "tolerance": 6,
        "limit": 30,
        "ranking": "balanced",
        "energy": "maintain",
        "diversity": "true"
    })

    candidates = []

    for candidate in data["recommendations"]:
        target = features(candidate["spotifyId"])

        if not target:
            continue

        style = style_similarity(source, target)

        relevance = (
            100 if candidate.get("sharedArtist")
            else 75 if candidate.get("familiarArtist")
            else 50
        )

        item = {
            **candidate,
            "styleScore": style["score"]
        }

        for mode in ["strict", "similar", "cross"]:
            item[mode] = round(style_rank(
                candidate["score"],
                style["score"],
                relevance,
                candidate.get("progressionScore", 50),
                mode=mode
            ), 2)

        candidates.append(item)

    for mode in ["v86", "similar", "strict", "cross"]:
        print("\nMODE:", mode.upper())

        ranked = (
            candidates if mode == "v86"
            else sorted(
                candidates,
                key=lambda t: t[mode],
                reverse=True
            )
        )

        for i, t in enumerate(ranked[:5], 1):
            print(
                f'{i}. {t["name"]} | '
                f'Mix {t["score"]} | '
                f'Style {t["styleScore"]} | '
                f'Rank {t.get(mode, t.get("rankScore"))}'
            )

        top = ranked[:5]
        valid = [
            t["styleScore"] for t in top
            if t["styleScore"] is not None
        ]

        if valid:
            print(
                "Top 5 average style:",
                round(sum(valid) / len(valid), 2)
            )

    report.append({
        "query": query,
        "source": seed,
        "candidates": candidates
    })

    print("\nRuntime:", round(
        time.perf_counter() - start, 2
    ), "seconds")

output = ROOT / "research/data/v87_benchmark.json"
output.write_text(json.dumps(report, indent=2))

db.close()

print("\n===== BENCHMARK COMPLETE =====")
print("Report:", output)
print("Production modified: NO")
print("Database modified: NO")
