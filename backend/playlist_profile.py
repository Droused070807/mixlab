from collections import Counter
import duckdb

from backend.personal_taste import (
    build_profile,
    artist_affinity,
    FEATURE_WEIGHTS
)

from backend.recording_quality import artist_set


def create_playlist_profile(tracks, db_path):
    unique = {}

    for track in tracks:
        identity = track.get("spotifyId")

        if identity and identity not in unique:
            unique[identity] = track

    tracks = list(unique.values())
    counts = Counter()

    for track in tracks:
        artists = track.get("artists") or ""

        if not artists:
            artists = track.get("name", "").partition(" — ")[2]

        counts.update(artist_set(artists))

    ids = list(dict.fromkeys(
        t.get("catalogId") or t["spotifyId"]
        for t in tracks
    ))

    features = list(FEATURE_WEIGHTS)
    metadata = {}

    if ids:
        db = duckdb.connect(str(db_path), read_only=True)

        try:
            rows = db.execute(
                "SELECT track_id, " +
                ", ".join(features) +
                " FROM tracks WHERE track_id IN "
                "(SELECT unnest(?))",
                [ids]
            ).fetchall()

            metadata = {
                row[0]: dict(zip(features, row[1:]))
                for row in rows
            }
        finally:
            db.close()

    audio = []
    exact_matches = 0
    alternate_matches = 0
    used_catalog_ids = set()

    for track in tracks:
        catalog_id = (
            track.get("catalogId") or track["spotifyId"]
        )

        if catalog_id not in metadata:
            continue

        if catalog_id == track["spotifyId"]:
            exact_matches += 1
        else:
            alternate_matches += 1

        if catalog_id in used_catalog_ids:
            continue

        used_catalog_ids.add(catalog_id)
        audio.append(metadata[catalog_id])

    profile = build_profile(audio)

    top_artists = [
        {
            "artist": artist,
            "tracks": count,
            "affinity": artist_affinity([artist], counts)
        }
        for artist, count in sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0])
        )[:20]
    ]

    return {
        "playlistTracks": len(tracks),
        "matchedTracks": exact_matches + alternate_matches,
        "exactMatches": exact_matches,
        "alternateMatches": alternate_matches,
        "profileTracks": len(audio),
        "metadataCoverage": round(
            100 * (exact_matches + alternate_matches)
            / max(1, len(tracks)), 2
        ),
        "artistCounts": dict(counts),
        "topArtists": top_artists,
        "audioProfile": profile,
        "popularityAvailable": False
    }
