import re
import unicodedata

def normalize(text):
    text = unicodedata.normalize("NFKC", text or "")
    return " ".join(
        text.casefold().replace("’", "'").split()
    )

def title_normalize(text):
    return re.sub(
        r"\s*[\(\[]\s*(?:feat\.?|ft\.?|with)\s+.*?[\)\]]",
        "",
        normalize(text)
    ).strip()

def artists_normalize(text):
    return {
        normalize(a)
        for a in re.split(r"[;,]", text or "")
        if a.strip()
    }

def find_match(db, item):
    from backend.main import COLS, track

    name = item.name
    duration = item.duration

    if " — " not in name or duration <= 0:
        return {"status": "insufficient_data"}

    title, artists = name.rsplit(" — ", 1)

    rows = db.execute(f"""
        SELECT {COLS}
        FROM tracks
        WHERE abs(duration_ms - ?) <= 3000
    """, [duration * 1000]).fetchall()

    candidates = []

    for row in rows:
        if title_normalize(row[1]) != title_normalize(title):
            continue

        if artists_normalize(row[2]) != artists_normalize(artists):
            continue

        candidate = track(row)
        candidate["durationDifference"] = round(
            abs(candidate["duration"] - duration), 3
        )
        candidates.append(candidate)

    candidates.sort(key=lambda c: (
        c["durationDifference"], c["spotifyId"]
    ))

    if not candidates:
        return {"status": "not_found"}

    first = candidates[0]

    consistent = all(
        c["key"] == first["key"]
        and abs(c["bpm"] - first["bpm"]) <= 1
        for c in candidates
    )

    if not consistent:
        return {
            "status": "ambiguous",
            "candidates": candidates[:10]
        }

    return {
        "status": "candidate_match",
        "match": {
            **first,
            "catalogId": first["spotifyId"],
            "spotifyId": item.spotifyId,
            "url": "https://open.spotify.com/track/" + item.spotifyId,
            "source": "Local catalog · alternate recording"
        }
    }
