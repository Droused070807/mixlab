import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/audio/beat_research"

tracks = json.loads(
    (BASE / "aligned_cues.json").read_text()
)

grids = {
    r["audioId"]: r
    for r in json.loads(
        (BASE / "pretrained_beat_benchmark.json").read_text()
    )
}

BARS = 8
candidates = []

for outgoing in tracks:
    for incoming in tracks:

        if outgoing["audioId"] == incoming["audioId"]:
            continue

        a_grid = grids[outgoing["audioId"]]["downbeats"]
        b_grid = grids[incoming["audioId"]]["downbeats"]

        for a in outgoing["cues"]:
            if not a["eligible"]:
                continue

            ai = a["barIndex"]

            if ai < BARS:
                continue

            a_start = a_grid[ai - BARS]
            a_end = a_grid[ai]
            a_duration = a_end - a_start

            # Prefer transitions in the latter half.
            if a_end < outgoing["duration"] * 0.5:
                continue

            for b in incoming["cues"]:
                if not b["eligible"]:
                    continue

                bi = b["barIndex"]

                if bi + BARS >= len(b_grid):
                    continue

                b_start = b_grid[bi]
                b_end = b_grid[bi + BARS]
                b_duration = b_end - b_start

                # Prefer incoming cues near the beginning.
                if b_start > incoming["duration"] * 0.35:
                    continue

                if min(a_duration, b_duration) <= 0:
                    continue

                if a_end > outgoing["duration"]:
                    continue

                if b_end > incoming["duration"]:
                    continue

                ratio = a_duration / b_duration

                if abs(ratio - 1) > 0.06:
                    continue

                a_bpm = 60 * BARS * 4 / a_duration
                b_bpm = 60 * BARS * 4 / b_duration

                cue_score = (
                    a["modelScore"] + b["modelScore"]
                ) / 2

                alignment_score = max(
                    0,
                    1 - (
                        abs(a["downbeatOffsetMs"])
                        + abs(b["downbeatOffsetMs"])
                    ) / 500
                )

                tempo_score = max(
                    0, 1 - abs(ratio - 1) / 0.06
                )

                score = 100 * (
                    0.45 * cue_score
                    + 0.30 * alignment_score
                    + 0.25 * tempo_score
                )

                candidates.append({
                    "outgoing": outgoing["filename"],
                    "incoming": incoming["filename"],
                    "outgoingAudioId": outgoing["audioId"],
                    "incomingAudioId": incoming["audioId"],
                    "outgoingStart": a_start,
                    "outgoingEnd": a_end,
                    "incomingStart": b_start,
                    "incomingEnd": b_end,
                    "outgoingBpm": a_bpm,
                    "incomingBpm": b_bpm,
                    "incomingTimeRatio": ratio,
                    "transitionSeconds": a_duration,
                    "bars": BARS,
                    "score": round(score, 3),
                    "status": "EXPERIMENTAL",
                })

candidates.sort(
    key=lambda x: x["score"],
    reverse=True
)

def stamp(t):
    return f"{int(t // 60)}:{t % 60:06.3f}"

print("===== TRANSITION CANDIDATES =====")
print("Total:", len(candidates))

for i, c in enumerate(candidates[:10], 1):
    print(f"\n#{i} | Score: {c['score']:.2f}")
    print("OUT:", c["outgoing"])
    print(
        stamp(c["outgoingStart"]),
        "->",
        stamp(c["outgoingEnd"])
    )
    print("IN:", c["incoming"])
    print(
        stamp(c["incomingStart"]),
        "->",
        stamp(c["incomingEnd"])
    )
    print(
        "BPM:",
        round(c["outgoingBpm"], 3),
        "/",
        round(c["incomingBpm"], 3)
    )
    print(
        "Stretch ratio:",
        round(c["incomingTimeRatio"], 6)
    )
    print(
        "Overlap:",
        round(c["transitionSeconds"], 3),
        "seconds"
    )

output = BASE / "transition_candidates.json"

output.write_text(
    json.dumps(candidates, indent=2, allow_nan=False)
)

print("\nSaved:", output)
print("Production modified: NO")
