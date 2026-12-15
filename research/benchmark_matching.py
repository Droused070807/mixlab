import duckdb
import json
import re
import unicodedata
import time
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent
db = duckdb.connect(
    str(ROOT / "data/mixlab.duckdb"),
    read_only=True
)

tracks = json.loads(
    (ROOT / "data/missing_tracks.json").read_text()
)

def normalize(text):
    text = unicodedata.normalize("NFKC", text or "")
    text = text.casefold().replace("’", "'")
    return " ".join(text.split())

def title_normalize(text):
    text = normalize(text)
    # Remove featured artist credits, but preserve
    # remix, live, acoustic and other version labels.
    text = re.sub(
        r"\s*[\(\[]\s*(?:feat\.?|ft\.?|with)\s+.*?[\)\]]",
        "",
        text
    )
    return text.strip()

def artists_normalize(text):
    return {
        normalize(a)
        for a in re.split(r"[;,]", text or "")
        if a.strip()
    }

def camelot(key, mode):
    major = [
        "8B","3B","10B","5B","12B","7B",
        "2B","9B","4B","11B","6B","1B"
    ]
    minor = [
        "5A","12A","7A","2A","9A","4A",
        "11A","6A","1A","8A","3A","10A"
    ]
    return (major if mode == 1 else minor)[int(key)]

results = []
counts = Counter()
start = time.perf_counter()

for track in tracks:
    name = track["name"]
    duration = track.get("duration", 0)

    if " — " not in name or not duration:
        counts["insufficient_data"] += 1
        continue

    title, artists = name.rsplit(" — ", 1)
    wanted_title = title_normalize(title)
    wanted_artists = artists_normalize(artists)

    rows = db.execute("""
        SELECT track_id, track_name, artists,
               duration_ms, bpm, musical_key,
               musical_mode
        FROM tracks
        WHERE abs(duration_ms - ?) <= 3000
    """, [duration * 1000]).fetchall()

    candidates = []

    for row in rows:
        tid, tname, tartists, ms, bpm, key, mode = row

        if title_normalize(tname) != wanted_title:
            continue

        if artists_normalize(tartists) != wanted_artists:
            continue

        candidates.append({
            "catalogId": tid,
            "title": tname,
            "artists": tartists,
            "bpm": bpm,
            "key": camelot(key, mode),
            "durationDifference": round(
                abs(ms / 1000 - duration), 3
            )
        })

    candidates.sort(
        key=lambda c: (
            c["durationDifference"],
            c["catalogId"]
        )
    )

    if not candidates:
        status = "not_found"
        selected = None
    else:
        first = candidates[0]

        consistent = all(
            c["key"] == first["key"]
            and abs(c["bpm"] - first["bpm"]) <= 1
            for c in candidates
        )

        if consistent:
            status = "candidate_match"
            selected = first
        else:
            status = "ambiguous"
            selected = None

    counts[status] += 1

    results.append({
        "originalId": track.get("spotifyId"),
        "name": name,
        "status": status,
        "selected": selected,
        "candidates": candidates
    })

    if selected:
        print(
            f"MATCH | {name} | "
            f"{selected['bpm']} BPM | "
            f"{selected['key']} | "
            f"{selected['durationDifference']}s diff"
        )
    else:
        print(f"{status.upper()} | {name}")

elapsed = time.perf_counter() - start
matched = counts["candidate_match"]

print("\n===== MATCHING BENCHMARK =====")
print("Missing tracks:", len(tracks))

for status, count in counts.items():
    print(status + ":", count)

print("Potential recovered:", matched)
print("Potential total:", 114 + matched, "/ 190")
print("Potential coverage:",
      round((114 + matched) / 190 * 100, 2), "%")
print("Runtime:", round(elapsed, 2), "seconds")
print("Playlist modified: NO")

output = ROOT / "data/matching_benchmark.json"
output.write_text(json.dumps(results, indent=2))

print("Report:", output)
db.close()
