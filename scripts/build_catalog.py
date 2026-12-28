"""Build the local DuckDB catalogs from a track-metadata file you already have.

python -m scripts.build_catalog tracks.csv [--output research/data]

Accepts CSV, TSV or Parquet with Spotify-style columns. Missing optional
values stay NULL; nothing is estimated or downloaded. Writes mixlab.duckdb and
mixlab_v87.duckdb (the same rows, as the API reads both names).
"""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

import duckdb

ALIASES = {
    "track_id": ("track_id", "id", "spotify_id"),
    "track_name": ("track_name", "name", "title"),
    "artists": ("artists", "artist_name", "track_artist", "artist"),
    "bpm": ("bpm", "tempo"),
    "musical_key": ("musical_key", "key"),
    "musical_mode": ("musical_mode", "mode"),
    "energy": ("energy",), "danceability": ("danceability",),
    "duration_ms": ("duration_ms",),
    "valence": ("valence",), "acousticness": ("acousticness",),
    "instrumentalness": ("instrumentalness",), "speechiness": ("speechiness",),
    "liveness": ("liveness",), "loudness": ("loudness",),
}
REQUIRED = ("track_id", "track_name", "artists", "bpm", "musical_key", "musical_mode")
RANGES = {"bpm": "BETWEEN 20 AND 400", "musical_key": "BETWEEN 0 AND 11", "musical_mode": "IN (0, 1)",
          "duration_ms": "> 0", "loudness": "BETWEEN -80 AND 10"}
UNIT = ("energy", "danceability", "valence", "acousticness", "instrumentalness", "speechiness", "liveness")
INTEGER = ("musical_key", "musical_mode", "duration_ms")


def build(source, output):
    targets = [output/name for name in ("mixlab.duckdb", "mixlab_v87.duckdb")]
    if any(t.exists() for t in targets):
        raise ValueError("A catalog already exists here; move it first")
    reader = "read_parquet(?)" if source.suffix.lower() == ".parquet" else "read_csv(?, all_varchar=true, header=true)"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        path = Path(folder)/"catalog.duckdb"
        with duckdb.connect(str(path)) as db:
            columns = {c[0].lower(): c[0] for c in db.execute(f"SELECT * FROM {reader} LIMIT 0", [str(source)]).description}
            found = {k: next((columns[a] for a in names if a in columns), None) for k, names in ALIASES.items()}
            missing = [k for k in REQUIRED if not found[k]]
            if missing:
                raise ValueError("Source lacks required columns: "+", ".join(missing))
            parts = []
            for name, column in found.items():
                if name in ("track_id", "track_name", "artists"):
                    parts.append(f'NULLIF(TRIM(CAST("{column}" AS VARCHAR)), \'\') AS {name}')
                    continue
                kind = "INTEGER" if name in INTEGER else "DOUBLE"
                if not column:
                    parts.append(f"CAST(NULL AS {kind}) AS {name}")
                    continue
                value = f'TRY_CAST(TRY_CAST("{column}" AS DOUBLE) AS {kind})'
                rule = "BETWEEN 0 AND 1" if name in UNIT else RANGES[name]
                parts.append(f"CASE WHEN {value} {rule} THEN {value} END AS {name}")  # invalid becomes unknown
            db.execute(f"CREATE TABLE raw AS SELECT {', '.join(parts)} FROM {reader}", [str(source)])
            total = db.execute("SELECT count(*) FROM raw").fetchone()[0]
            db.execute("""CREATE TABLE tracks AS SELECT * FROM raw
                          WHERE track_id IS NOT NULL AND track_name IS NOT NULL
                          QUALIFY row_number() OVER (PARTITION BY track_id ORDER BY track_name, artists) = 1""")
            kept, playable = db.execute("""SELECT count(*), count(*) FILTER (WHERE bpm IS NOT NULL
                          AND musical_key IS NOT NULL AND musical_mode IS NOT NULL) FROM tracks""").fetchone()
            if not kept:
                raise ValueError("No valid tracks in source")
            db.execute("DROP TABLE raw")
        copy = Path(folder)/"copy.duckdb"
        shutil.copyfile(path, copy)
        for temporary, target in zip((path, copy), targets):
            temporary.chmod(0o644)
            temporary.replace(target)
    return dict(sourceRows=total, tracks=kept, withBpmAndKey=playable,
                absentColumns=[k for k, v in found.items() if not v], files=[str(t) for t in targets])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", type=Path)
    p.add_argument("--output", type=Path, default=Path("research/data"))
    args = p.parse_args()
    try:
        print(json.dumps(build(args.source, args.output), indent=2))
    except (ValueError, duckdb.Error) as exc:
        p.exit(2, f"Catalog not built: {exc}\n")
