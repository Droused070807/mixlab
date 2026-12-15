import json
import hashlib
from pathlib import Path
from collections import defaultdict

BASE = Path("research/audio/beat_research")

source = BASE / "transition_intelligence.json"
data = json.loads(source.read_text())

assert data["version"] == "9.7a"

for name, expected in data["sourceHashes"].items():
    actual = hashlib.sha256(
        (BASE / name).read_bytes()
    ).hexdigest()

    assert actual == expected, name

MIN_SOLO_SECONDS = 20
MAX_TRACKS = 9

graph = defaultdict(list)

approved = [
    r for r in data["options"]
    if r["status"] == "LISTENER_APPROVED"
    and r["technique"] in {
        "SMOOTH", "BASS_SWAP"
    }
]

for row in approved:
    c = row["candidate"]

    assert c["individualBarValidation"] == "PASS"

    graph[c["outgoingAudioId"]].append(row)

paths = []

def search(current, visited, edges):
    if edges:
        paths.append(list(edges))

    if len(visited) >= MAX_TRACKS:
        return

    for row in graph.get(current, []):
        c = row["candidate"]
        incoming = c["incomingAudioId"]

        if incoming in visited:
            continue

        if edges:
            previous = edges[-1]["candidate"]

            solo = (
                c["outgoingStart"]
                - previous["incomingEnd"]
            )

            if solo < MIN_SOLO_SECONDS:
                continue

        search(
            incoming,
            visited | {incoming},
            edges + [row]
        )

for start in graph:
    search(start, {start}, [])

assert paths, "No approved sequences available"

def path_score(edges):
    return (
        len(edges),
        min(r["averageRating"] for r in edges),
        sum(r["averageRating"] for r in edges),
        sum(r["ratingCount"] for r in edges),
        sum(r["technicalScore"] for r in edges)
    )

paths.sort(key=path_score, reverse=True)

best = paths[0]

tracks = [
    best[0]["candidate"]["outgoing"]
] + [
    r["candidate"]["incoming"]
    for r in best
]

print("===== CONTINUOUS MIX PLANNER =====")
print("Approved options:", len(approved))
print("Feasible sequences:", len(paths))
print("Selected tracks:", len(tracks))
print("Transitions:", len(best))

print("\n===== SELECTED DJ SET =====")

for i, track in enumerate(tracks, 1):
    print(f"{i:02d}. {track}")

print("\n===== TRANSITION TIMELINE =====")

for i, row in enumerate(best, 1):
    c = row["candidate"]

    print(f"\nTRANSITION {i}")

    print(c["outgoing"], "->", c["incoming"])

    print("Technique:", row["technique"])
    print("Ratings:", row["ratings"])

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

    print(
        "Stretch ratio:",
        round(c["incomingTimeRatio"], 6)
    )

    if i > 1:
        previous = best[i-2]["candidate"]

        solo = (
            c["outgoingStart"]
            - previous["incomingEnd"]
        )

        print(
            "Solo playback before transition:",
            round(solo, 2), "seconds"
        )

        assert solo >= MIN_SOLO_SECONDS

output = BASE / "continuous_mix_plan.json"

output.write_text(json.dumps({
    "version": "9.8a",
    "status": "RESEARCH_ONLY",
    "sourceSha256": hashlib.sha256(
        source.read_bytes()
    ).hexdigest(),
    "policy": "LISTENER_APPROVED_ONLY",
    "minimumSoloSeconds": MIN_SOLO_SECONDS,
    "feasibleSequences": len(paths),
    "tracks": tracks,
    "transitions": best,
    "averageListenerRating": (
        sum(r["averageRating"] for r in best)
        / len(best)
    )
}, indent=2, allow_nan=False))

print("\n===== PLANNING COMPLETE =====")
print("Repeated tracks: NO")
print("Unapproved transitions: NO")
print("Overlapping transition windows: NO")
print("Saved:", output)
print("Production modified: NO")
