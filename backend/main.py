from pathlib import Path
from contextlib import contextmanager
import duckdb

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "research/data/mixlab.duckdb"

app = FastAPI(title="MixLab Discovery API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000"
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"]
)

MAJOR = [
    "8B","3B","10B","5B","12B","7B",
    "2B","9B","4B","11B","6B","1B"
]

MINOR = [
    "5A","12A","7A","2A","9A","4A",
    "11A","6A","1A","8A","3A","10A"
]

@contextmanager
def connection():
    db = duckdb.connect(str(DB), read_only=True)
    try:
        yield db
    finally:
        db.close()

def camelot(key, mode):
    return (MAJOR if mode == 1 else MINOR)[int(key)]

def harmonic(a, b):
    x, y = int(a[:-1]), int(b[:-1])
    if a == b:
        return 1.0
    if x == y:
        return 0.95
    if a[-1] == b[-1] and (x-y) % 12 in (1,11):
        return 0.9
    return 0.0

def track(row):
    return {
        "spotifyId": row[0],
        "name": row[1] + " — " + (row[2] or ""),
        "title": row[1],
        "artists": row[2],
        "bpm": row[3],
        "key": camelot(row[4], row[5]),
        "energy": row[6],
        "danceability": row[7],
        "duration": (row[8] or 0) / 1000,
        "url": "https://open.spotify.com/track/" + row[0],
        "source": "Local catalog"
    }

COLS = """
track_id, track_name, artists, bpm,
musical_key, musical_mode,
energy, danceability, duration_ms
"""

class MetadataRequest(BaseModel):
    ids: list[str] = Field(max_length=1000)

@app.get("/api/health")
def health():
    with connection() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM tracks"
        ).fetchone()[0]
    return {"status": "ready", "tracks": count}

def search_normalize(value):
    import re
    import unicodedata

    value = unicodedata.normalize("NFKD", value.lower())
    value = "".join(
        c for c in value
        if not unicodedata.combining(c)
    )
    value = re.sub(r"['’]", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


@app.get("/api/search")
def search(
    q: str = Query(min_length=2, max_length=200),
    limit: int = Query(20, ge=1, le=50)
):
    query = search_normalize(q)
    tokens = query.split()

    if not tokens:
        return {"tracks": []}

    clauses = " AND ".join(
        "contains(search_text, ?)" for _ in tokens
    )

    with connection() as db:
        rows = db.execute(f"""
            WITH normalized AS (
                SELECT {COLS},
                    trim(regexp_replace(
                        regexp_replace(
                            lower(strip_accents(track_name)),
                            '[’'']', '', 'g'
                        ),
                        '[^a-z0-9]+', ' ', 'g'
                    )) AS title_norm,
                    trim(regexp_replace(
                        regexp_replace(
                            lower(strip_accents(artists)),
                            '[’'']', '', 'g'
                        ),
                        '[^a-z0-9]+', ' ', 'g'
                    )) AS artist_norm
                FROM tracks
            ),
            searchable AS (
                SELECT *,
                    concat_ws(' ', title_norm, artist_norm)
                    AS search_text
                FROM normalized
            ),
            ranked AS (
                SELECT *,
                    CASE
                        WHEN search_text = ? THEN 120
                        WHEN concat_ws(' ', artist_norm, title_norm) = ? THEN 120
                        WHEN title_norm = ? THEN 100
                        WHEN starts_with(title_norm, ?) THEN 80
                        WHEN contains(title_norm, ?) THEN 60
                        ELSE 20
                    END AS relevance
                FROM searchable
                WHERE {clauses}
            ),
            deduplicated AS (
                SELECT *,
                    ROW_NUMBER() OVER (
                        PARTITION BY title_norm, artist_norm,
                            musical_key, musical_mode,
                            round(bpm)
                        ORDER BY relevance DESC, track_id
                    ) AS rn
                FROM ranked
            )
            SELECT {COLS}
            FROM deduplicated
            WHERE rn = 1
            ORDER BY relevance DESC,
                length(track_name), track_id
            LIMIT ?
        """, [
            query, query, query, query, query,
            *tokens, limit
        ]).fetchall()

    return {"tracks": [track(r) for r in rows]}


@app.post("/api/metadata")
def metadata(body: MetadataRequest):
    if not body.ids:
        return {"tracks": [], "matched": 0}

    with connection() as db:
        rows = db.execute(f"""
            SELECT {COLS}
            FROM tracks
            WHERE track_id IN (
                SELECT unnest(?)
            )
        """, [body.ids]).fetchall()

    return {
        "tracks": [track(r) for r in rows],
        "matched": len(rows),
        "requested": len(set(body.ids))
    }

@app.get("/api/recommend")
def recommend(
    id: str,
    limit: int = Query(20, ge=1, le=50),
    tolerance: float = Query(6, ge=1, le=15)
):
    with connection() as db:
        seed = db.execute(f"""
            SELECT {COLS}
            FROM tracks
            WHERE track_id=?
        """, [id]).fetchone()

        if not seed:
            raise HTTPException(404, "Track not found")

        source = track(seed)
        bpm = source["bpm"]

        rows = db.execute(f"""
            SELECT {COLS}
            FROM tracks
            WHERE track_id != ?
            AND (
                abs(bpm - ?) <= ?
                OR abs(bpm * 2 - ?) <= ?
                OR abs(bpm / 2 - ?) <= ?
            )
        """, [
            id,
            bpm, tolerance,
            bpm, tolerance,
            bpm, tolerance
        ]).fetchall()

    results = []

    for row in rows:
        candidate = track(row)

        if candidate["title"].casefold() == source["title"].casefold():
            continue

        options = [
            (candidate["bpm"], "Normal"),
            (candidate["bpm"] * 2, "Double-time"),
            (candidate["bpm"] / 2, "Half-time")
        ]

        adjusted, timing = min(
            options,
            key=lambda x: abs(x[0] - bpm)
        )

        difference = abs(adjusted - bpm)
        tempo_score = max(0, 1 - difference/tolerance)

        key_score = harmonic(
            source["key"], candidate["key"]
        )

        if key_score == 0:
            continue

        energy_score = (
            1 - abs(source["energy"] - candidate["energy"])
            if source["energy"] is not None
            and candidate["energy"] is not None else 0.5
        )

        dance_score = (
            1 - abs(
                source["danceability"] -
                candidate["danceability"]
            )
            if source["danceability"] is not None
            and candidate["danceability"] is not None else 0.5
        )

        score = 100 * (
            0.40 * tempo_score +
            0.40 * key_score +
            0.15 * energy_score +
            0.05 * dance_score
        )

        candidate.update({
            "score": round(score, 1),
            "bpmDifference": round(difference, 2),
            "timing": timing,
            "harmonicCompatibility": key_score
        })

        results.append(candidate)

    results.sort(
        key=lambda x: (-x["score"], x["spotifyId"])
    )

    unique = []
    seen = set()

    for item in results:
        signature = (
            item["title"].casefold(),
            (item["artists"] or "").casefold()
        )

        if signature in seen:
            continue

        seen.add(signature)
        unique.append(item)

        if len(unique) >= limit:
            break

    return {
        "source": source,
        "recommendations": unique,
        "popularityAvailable": False
    }


from backend.matching import find_match

class MatchItem(BaseModel):
    spotifyId: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=500)
    duration: float = Field(gt=0, le=86400)

class MatchRequest(BaseModel):
    tracks: list[MatchItem] = Field(max_length=250)

@app.post("/api/match")
def match_tracks(body: MatchRequest):
    results = []

    with connection() as db:
        for item in body.tracks:
            result = find_match(db, item)
            results.append({
                "spotifyId": item.spotifyId,
                **result
            })

    return {
        "results": results,
        "matched": sum(
            r["status"] == "candidate_match"
            for r in results
        ),
        "requested": len(body.tracks)
    }


from backend.matching import find_match

class MatchItem(BaseModel):
    spotifyId: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=500)
    duration: float = Field(gt=0, le=86400)

class MatchRequest(BaseModel):
    tracks: list[MatchItem] = Field(max_length=250)

@app.post("/api/match")
def match_tracks(body: MatchRequest):
    results = []

    with connection() as db:
        for item in body.tracks:
            result = find_match(db, item)
            results.append({
                "spotifyId": item.spotifyId,
                **result
            })

    return {
        "results": results,
        "matched": sum(
            r["status"] == "candidate_match"
            for r in results
        ),
        "requested": len(body.tracks)
    }
