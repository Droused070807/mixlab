from pathlib import Path
from backend.database import catalog_connection
from collections import Counter
from backend.recording_quality import (
    normalize, base_title, artist_set,
    rejection_reason, explain
)
from backend.verified_metadata import VERIFIED_RECORDINGS, verified_track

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

def connection():
    return catalog_connection(DB)


def camelot(key, mode):
    # -1 is a common unknown-key sentinel, not the last Camelot entry.
    if key not in range(12) or mode not in (0, 1):
        return ""
    return (MAJOR if mode == 1 else MINOR)[int(key)]


def harmonic(a, b):
    if a not in MAJOR + MINOR or b not in MAJOR + MINOR:
        return 0.0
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


class VerifiedMetadataItem(BaseModel):
    spotifyId: str = Field(max_length=128)
    isrc: str = Field(max_length=32)


class VerifiedMetadataRequest(BaseModel):
    tracks: list[VerifiedMetadataItem] = Field(max_length=1000)

@app.get("/api/health")
def health():
    with connection() as db:
        # A count alone can pass against a database with an incompatible schema.
        db.execute(f"SELECT {COLS} FROM tracks LIMIT 0")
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
    import re

    from backend.recording_quality import (
        normalize, rejection_reason, artist_set
    )

    def alias(value):
        return re.sub(
            r"\bfe!n\b", "fein", value,
            flags=re.I
        )

    query = search_normalize(alias(q))
    tokens = query.split()
    raw_query = q.strip().casefold()

    if not tokens:
        return {"tracks": []}

    clauses = " AND ".join(
        "contains(' ' || search_text || ' ', ?)"
        for _ in tokens
    )

    with connection() as db:
        rows = db.execute(f"""
            WITH normalized AS (
                SELECT {COLS},
                    trim(regexp_replace(
                        regexp_replace(
                            replace(
                                lower(strip_accents(track_name)),
                                'fe!n', 'fein'
                            ),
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
            )
            SELECT {COLS}
            FROM searchable
            WHERE {clauses}
            ORDER BY
                CASE
                    WHEN search_text = ? THEN 120
                    WHEN concat_ws(
                        ' ', artist_norm, title_norm
                    ) = ? THEN 120
                    WHEN title_norm = ? THEN 100
                    WHEN starts_with(
                        title_norm, ? || ' '
                    ) THEN 80
                    ELSE 20
                END DESC,
                length(track_name),
                track_id
            LIMIT 1000
        """, [
            *[" " + t + " " for t in tokens],
            query, query, query, query
        ]).fetchall()

    empty_source = {
        "title": "",
        "artists": "",
        "spotifyId": ""
    }

    results = []

    for row in rows:
        t = track(row)

        reason = rejection_reason(
            empty_source, t,
            remixes=True,
            instrumentals=True,
            live=True
        )

        if reason:
            continue

        title = search_normalize(alias(t["title"]))
        artists = search_normalize(t["artists"])

        clean_title = re.sub(
            r"\b(feat|featuring|ft)\b.*$",
            "", title
        ).strip()

        title_tokens = set(clean_title.split())
        artist_tokens = set(artists.split())
        query_tokens = set(tokens)

        relevance = 0

        if title == query or clean_title == query:
            relevance = 200

        if query in (
            title + " " + artists,
            artists + " " + title
        ):
            relevance = max(relevance, 300)

        for split in range(1, len(tokens)):
            left = " ".join(tokens[:split])
            right = " ".join(tokens[split:])

            for title_query, artist_query in [
                (left, right), (right, left)
            ]:
                artist_words = set(artist_query.split())

                if not artist_words <= artist_tokens:
                    continue

                if clean_title == title_query:
                    relevance = max(relevance, 280)

                elif title.startswith(title_query + " "):
                    relevance = max(relevance, 220)

        if title.startswith(query + " "):
            relevance = max(relevance, 160)

        if query_tokens <= title_tokens | artist_tokens:
            relevance = max(relevance, 60)

        # Preserve literal punctuation before alias ranking.
        literal_title = re.sub(
            r"\s*\(feat(?:uring)?\.?\s+.*$",
            "", t["title"],
            flags=re.I
        ).strip().casefold()

        if "!" in raw_query and literal_title == raw_query:
            relevance = max(relevance, 350)

        variant = bool(re.search(
            r"\b(remix|remaster|remastered|live|"
            r"instrumental|radio edit|extended mix|"
            r"re recorded|original version)\b",
            title
        ))

        if variant:
            relevance -= 15

        results.append((relevance, t))

    results.sort(key=lambda item: (
        -item[0],
        len(item[1]["title"]),
        item[1]["spotifyId"]
    ))

    unique = []

    def dedup_title(t):
        value = normalize(t["title"])

        value = re.sub(
            r"\b(?:\d{4}\s+)?remaster(?:ed)?"
            r"(?:\s+\d{4})?$",
            "", value
        ).strip()

        value = re.sub(
            r"\boriginal version$", "", value
        ).strip()

        return value

    for _, candidate in results:
        duplicate = False

        for previous in unique:
            if candidate["spotifyId"] == previous["spotifyId"]:
                duplicate = True
                break

            if dedup_title(candidate) != dedup_title(previous):
                continue

            if artist_set(candidate["artists"]) != artist_set(
                previous["artists"]
            ):
                continue

            a = candidate.get("duration") or 0
            b = previous.get("duration") or 0

            bpm_a = candidate.get("bpm") or 0
            bpm_b = previous.get("bpm") or 0

            if (
                a > 0 and b > 0
                and abs(a - b) <= 5
                and bpm_a > 0 and bpm_b > 0
                and abs(bpm_a - bpm_b) <= 2
                and candidate["key"]
                and candidate["key"] == previous["key"]
            ):
                duplicate = True
                break

        if not duplicate:
            unique.append(candidate)

        if len(unique) >= limit:
            break

    return {"tracks": unique}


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


@app.post("/api/metadata/verified")
def verified_metadata(body: VerifiedMetadataRequest):
    return {"tracks": [match for item in body.tracks
            if (match := verified_track(item.spotifyId, item.isrc))]}

from backend.style_similarity import style_similarity
from backend.recording_quality import same_recording
from pathlib import Path as StylePath

STYLE_DB = (
    StylePath(__file__).resolve().parents[1]
    / "research/data/mixlab_v87.duckdb"
)

STYLE_COLS = (
    "valence", "acousticness", "instrumentalness",
    "speechiness", "liveness", "loudness"
)

@app.get("/api/recommend")
def recommend(
    id: str,
    limit: int = Query(20, ge=1, le=50),
    tolerance: float = Query(6, ge=1, le=15),
    remixes: bool = True,
    instrumentals: bool = False,
    live: bool = False,
    ranking: str = Query("balanced", pattern="^(balanced|harmonic|familiar)$"),
    energy: str = Query("maintain", pattern="^(maintain|up|down)$"),
    diversity: bool = True,
    familiar: str = Query("", max_length=8000),
    style: str = Query(
        "legacy",
        pattern="^(legacy|strict|similar|cross)$"
    )
):
    return _recommend(
        id=id,
        limit=limit,
        tolerance=tolerance,
        remixes=remixes,
        instrumentals=instrumentals,
        live=live,
        ranking=ranking,
        energy=energy,
        diversity=diversity,
        familiar=familiar,
        style=style
    )


def _recommend(
    id: str,
    limit: int = Query(20, ge=1, le=50),
    tolerance: float = Query(6, ge=1, le=15),
    remixes: bool = True,
    instrumentals: bool = False,
    live: bool = False,
    ranking: str = Query("balanced", pattern="^(balanced|harmonic|familiar)$"),
    energy: str = Query("maintain", pattern="^(maintain|up|down)$"),
    diversity: bool = True,
    familiar: str = Query("", max_length=8000),
    style: str = Query(
        "legacy",
        pattern="^(legacy|strict|similar|cross)$"
    ),
    personal_profile=None,
    personal_strength=0.0
):
    style_enabled = style != "legacy"

    columns = COLS
    if style_enabled:
        columns += ", " + ", ".join(STYLE_COLS)

    with (
        catalog_connection(STYLE_DB, "Style catalog")
        if style_enabled else connection()
    ) as db:
        if id.startswith("verified:"):
            recording = VERIFIED_RECORDINGS.get(id.removeprefix("verified:"))
            if not recording:
                raise HTTPException(404, "Track not found")
            source = {**recording, "spotifyId": id,
                      "name": recording["title"] + " — " + recording["artists"]}
            seed = None
        else:
            seed = db.execute(f"""
                SELECT {columns}
                FROM tracks
                WHERE track_id=?
            """, [id]).fetchone()

            if not seed:
                raise HTTPException(404, "Track not found")

            source = track(seed[:-6] if style_enabled else seed)

        source_features = {
            "danceability": source["danceability"]
        }

        if style_enabled and seed is not None:
            source_features.update(zip(STYLE_COLS, seed[-6:]))
        bpm = source["bpm"]
        if not source["key"]:
            raise HTTPException(422, "Seed has no valid musical key")
        if bpm is None or not 0 < bpm <= 300:
            raise HTTPException(422, "Seed has no valid BPM")

        compatible_keys = [
            (key, mode)
            for key in range(12)
            for mode in (0, 1)
            if harmonic(source["key"], camelot(key, mode)) > 0
        ]

        key_filter = " OR ".join(
            "(musical_key = ? AND musical_mode = ?)"
            for _ in compatible_keys
        )

        key_params = [
            value
            for pair in compatible_keys
            for value in pair
        ]

        rows = db.execute(f"""
            SELECT {columns}
            FROM tracks
            WHERE track_id != ?
            AND (
                abs(bpm - ?) <= ?
                OR abs(bpm * 2 - ?) <= ?
                OR abs(bpm / 2 - ?) <= ?
            )
            AND ({key_filter})
        """, [
            id,
            bpm, tolerance,
            bpm, tolerance,
            bpm, tolerance,
            *key_params
        ]).fetchall()

    results = []
    rejected = Counter()
    known_artists = artist_set(familiar)
    seed_artists = artist_set(source["artists"])

    for row in rows:
        candidate = track(row[:-6] if style_enabled else row)

        reason = rejection_reason(
            source, candidate, remixes, instrumentals, live
        )

        if reason:
            rejected[reason] += 1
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

        candidate_artists = artist_set(candidate["artists"])
        shared = bool(seed_artists & candidate_artists)
        familiar_artist = bool(known_artists & candidate_artists)

        relevance = (
            100 if shared else
            75 if familiar_artist else 50
        )

        source_energy = source["energy"]
        target_energy = candidate["energy"]
        energy_delta = None
        progression = 50.0

        if source_energy is not None and target_energy is not None:
            energy_delta = target_energy - source_energy

            desired = {
                "maintain": source_energy,
                "up": min(1.0, source_energy + 0.15),
                "down": max(0.0, source_energy - 0.15)
            }[energy]

            progression = 100 * max(
                0, 1 - abs(target_energy - desired)
            )

        directional = energy in ("up", "down")

        if energy_delta is not None:
            if energy == "up" and energy_delta < 0:
                progression *= 0.25
            elif energy == "down" and energy_delta > 0:
                progression *= 0.25

        energy_weight = 0.25 if directional else 0.10

        if ranking == "harmonic":
            rank_score = score
        else:
            relevance_weight = (
                0.25 if ranking == "familiar" else 0.15
            )

            compatibility_weight = (
                1 - relevance_weight - energy_weight
            )

            rank_score = (
                compatibility_weight * score +
                relevance_weight * relevance +
                energy_weight * progression
            )

        style_score = None
        style_coverage = None

        if style_enabled:
            target_features = {
                "danceability": candidate["danceability"]
            }
            target_features.update(zip(STYLE_COLS, row[-6:]))

            style_result = style_similarity(
                source_features, target_features
            )

            style_score = style_result["score"]
            style_coverage = style_result["coverage"]

            if style_score is not None and ranking != "harmonic":
                sw = {
                    "strict": 0.40,
                    "similar": 0.30,
                    "cross": 0.05
                }[style]

                rw = 0.25 if ranking == "familiar" else 0.10
                ew = 0.25 if directional else 0.15
                cw = 1 - sw - rw - ew

                rank_score = (
                    cw * score +
                    sw * style_score +
                    rw * relevance +
                    ew * progression
                )

        personal = {
            "artistAffinity": None,
            "tasteSimilarity": None,
            "personalScore": None
        }

        base_rank = rank_score

        if personal_profile is not None:
            personal_features = {
                "energy": candidate["energy"],
                "danceability": candidate["danceability"]
            }

            if style_enabled:
                personal_features.update(
                    zip(STYLE_COLS, row[-6:])
                )

            personal = candidate_personalization(
                personal_features,
                candidate_artists,
                personal_profile
            )

            if ranking != "harmonic":
                rank_score = compatibility_first_rank(
                    rank_score,
                    personal["personalScore"],
                    score,
                    personal_strength
                )

        candidate.update({
            **personal,
            "baseRankScore": round(base_rank, 3),
            "styleScore": style_score,
            "styleCoverage": style_coverage,
            "score": round(score, 1),
            "rankScore": round(rank_score, 3),
            "energyDelta": (
                round(energy_delta, 3)
                if energy_delta is not None else None
            ),
            "progressionScore": round(progression, 1),
            "sharedArtist": shared,
            "familiarArtist": familiar_artist,
            "bpmDifference": round(difference, 2),
            "timing": timing,
            "harmonicCompatibility": key_score
        })

        candidate["_adjusted"] = adjusted
        candidate["_difference"] = difference
        candidate["_energy_delta"] = energy_delta

        results.append(candidate)

    results.sort(
        key=lambda x: (-x["rankScore"], -x["score"], x["spotifyId"])
    )

    unique = []
    seen = set()
    artist_counts = Counter()

    for item in results:
        signature = (
            base_title(item["title"]),
            tuple(sorted(artist_set(item["artists"])))
        )

        if signature in seen or any(
            same_recording(item, previous)
            for previous in unique
        ):
            rejected["duplicate_recording"] += 1
            continue

        artists = artist_set(item["artists"])

        if diversity and any(
            artist_counts[a] >= 2 for a in artists
        ):
            rejected["artist_diversity"] += 1
            continue

        seen.add(signature)
        unique.append(item)
        artist_counts.update(artists)

        if len(unique) >= limit:
            break

    for candidate in unique:
        adjusted = candidate.pop("_adjusted")
        difference = candidate.pop("_difference")
        energy_delta = candidate.pop("_energy_delta")

        reasons, adjustment = explain(
            source, candidate, adjusted,
            difference, candidate["harmonicCompatibility"]
        )

        if candidate["familiarArtist"] and not candidate["sharedArtist"]:
            reasons.append("Artist in your playlist")

        if energy_delta is not None:
            if energy_delta > 0.08:
                reasons.append("Higher energy")
            elif energy_delta < -0.08:
                reasons.append("Lower energy")
            else:
                reasons.append("Similar energy")

        style_score = candidate["styleScore"]

        if style_score is not None and style_score >= 85:
            reasons.append("Similar audio characteristics")

        candidate["reasons"] = reasons
        candidate["tempoAdjustment"] = adjustment

    return {
        "source": source,
        "recommendations": unique,
        "popularityAvailable": False,
        "ranking": ranking,
        "style": style,
        "styleAvailable": style_enabled,
        "energy": energy,
        "diversity": diversity,
        "filtered": dict(rejected),
        "candidatesEvaluated": len(rows)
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


# V8.9B — Personal playlist profile
from pydantic import BaseModel, Field
from backend.playlist_profile import create_playlist_profile


class ProfileTrack(BaseModel):
    spotifyId: str = Field(min_length=1, max_length=128)
    catalogId: str | None = Field(default=None, max_length=128)
    name: str = Field(default="", max_length=1000)
    artists: str = Field(default="", max_length=1000)


class PlaylistProfileRequest(BaseModel):
    tracks: list[ProfileTrack] = Field(max_length=1000)


@app.post("/api/profile")
def playlist_profile(request: PlaylistProfileRequest):
    return create_playlist_profile(
        [t.model_dump() for t in request.tracks],
        STYLE_DB
    )


# V8.9C — Personalized recommendations
from backend.personal_taste import (
    candidate_personalization,
    personalized_rank,
    protected_personalized_rank,
    compatibility_first_rank
)


class PersonalizedRecommendationRequest(PlaylistProfileRequest):
    id: str = Field(min_length=1, max_length=128)
    limit: int = Field(default=30, ge=1, le=100)
    tolerance: float = Field(default=6, ge=1, le=15)
    strength: float = Field(default=0.25, ge=0, le=0.60)
    ranking: str = "balanced"
    style: str = "similar"
    energy: str = "maintain"
    diversity: bool = True
    remixes: bool = True
    instrumentals: bool = False
    live: bool = False
    familiar: str = Field(default="", max_length=8000)


@app.post("/api/recommend/personalized")
def personalized_recommend(request: PersonalizedRecommendationRequest):
    if request.ranking not in ("balanced", "familiar", "harmonic"):
        raise HTTPException(422, "Invalid ranking")

    if request.style not in ("legacy", "similar", "strict", "cross"):
        raise HTTPException(422, "Invalid style")

    if request.energy not in ("maintain", "up", "down"):
        raise HTTPException(422, "Invalid energy")

    profile = create_playlist_profile(
        [t.model_dump() for t in request.tracks],
        STYLE_DB
    )

    params = request.model_dump(
        exclude={"tracks", "strength"}
    )

    result = _recommend(
        **params,
        personal_profile=profile,
        personal_strength=request.strength
    )

    result["personalization"] = {
        "strength": request.strength,
        "applied": (
            request.strength > 0
            and request.ranking != "harmonic"
            and profile["playlistTracks"] > 0
        ),
        "playlistTracks": profile["playlistTracks"],
        "metadataCoverage": profile["metadataCoverage"]
    }

    return result


# V9.1C local audio API
from backend.audio_api import router as audio_router

app.include_router(audio_router)
