"""Shared metadata compatibility; not a measurement of actual audio."""
import math
import re

KEY = re.compile(r"^(?:[1-9]|1[012])[AB]$")


def valid_bpm(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 < value <= 300


def valid_key(value):
    return isinstance(value, str) and bool(KEY.fullmatch(value))


def harmonic(a, b):
    if not valid_key(a) or not valid_key(b):
        return 0.0
    if a == b:
        return 1.0
    x, y = int(a[:-1]), int(b[:-1])
    if x == y:
        return .95
    if a[-1] == b[-1] and (x-y) % 12 in (1, 11):
        return .9
    return 0.0


def feature_similarity(a, b):
    if all(isinstance(x, (int, float)) and math.isfinite(x) and 0 <= x <= 1 for x in (a, b)):
        return 1 - abs(a-b)
    return .5


def metadata_score(seed, candidate, tolerance):
    if not valid_bpm(seed.get("bpm")) or not valid_bpm(candidate.get("bpm")) or not 0 < tolerance <= 15:
        return None
    bpm = seed["bpm"]
    target = candidate["bpm"]
    adjusted, timing = min([(target, "Normal"), (target*2, "Double-time"),
                            (target/2, "Half-time")], key=lambda x: abs(x[0]-bpm))
    difference = abs(adjusted-bpm)
    key_score = harmonic(seed.get("key"), candidate.get("key"))
    if not key_score or difference > tolerance:
        return None
    tempo = max(0, 1-difference/tolerance)
    energy = feature_similarity(seed.get("energy"), candidate.get("energy"))
    dance = feature_similarity(seed.get("danceability"), candidate.get("danceability"))
    score = 100*(.40*tempo+.40*key_score+.15*energy+.05*dance)
    return {
        "rawScore": score,
        "adjusted": adjusted,
        "difference": difference,
        "timing": timing,
        "harmonicCompatibility": key_score,
        "metadataComponents": {"Tempo": 100*tempo, "Harmony": 100*key_score,
                               "Energy": 100*energy, "Danceability": 100*dance},
        "missingComponents": [name for name, field in (("Energy","energy"),("Danceability","danceability"))
                             if not all(isinstance(t.get(field),(int,float)) and
                                        math.isfinite(t[field]) and 0 <= t[field] <= 1 for t in (seed,candidate))],
    }


def playlist_rank(seed, tracks, tolerance, limit=30):
    # Match the browser playlist engine's stable ordering and duplicate policy.
    seed_id = seed.get("spotifyId") or seed.get("name")
    rows = []
    for track in tracks:
        if (track.get("spotifyId") or track.get("name")) == seed_id or track.get("name") == seed.get("name"):
            continue
        match = metadata_score(seed, track, tolerance)
        if match is None:
            continue
        fields = track["name"].split(" — ")
        rows.append({**track, "title": track.get("title") or fields[0],
                     "artists": track.get("artists") or " — ".join(fields[1:]),
                     "score": math.floor(match["rawScore"]*10+.5)/10,
                     "bpmDifference": math.floor(match["difference"]*100+.5)/100,
                     "timing": match["timing"], "harmonicCompatibility": match["harmonicCompatibility"],
                     "metadataComponents": match["metadataComponents"], "missingComponents": match["missingComponents"]})
    rows.sort(key=lambda r: -r["score"])
    unique, seen = [], set()
    for row in rows:
        key = row.get("spotifyId") or row["name"]
        if key not in seen:
            unique.append(row)
            seen.add(key)
            if len(unique) >= limit:
                break
    return unique
