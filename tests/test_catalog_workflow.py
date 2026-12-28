"""Catalog build plus imported playlist to recommendation, with generated metadata only."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import duckdb
from fastapi.testclient import TestClient

from backend import audio_api, main
from scripts.build_catalog import build

HEADER = ["id", "name", "artists", "tempo", "key", "mode", "energy", "danceability", "duration_ms",
          "valence", "acousticness", "instrumentalness", "speechiness", "liveness", "loudness"]


def row(aid, name, artist, bpm=120, key=0, energy=.6):
    return [aid, name, artist, bpm, key, 1, energy, .7, 180000, .5, .2, .1, .1, .1, -8]


class CatalogWorkflowTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root/"tracks.csv"
        self.write([row("s1", "Alpha", "One"), row("s2", "Beta, Part 2", "Two", 121), row("s3", "Gamma", "Three", 122),
                    row("s3", "Gamma", "Three", 122), row("bad", "Broken", "Four", 0, 14, 7), ["", "No id", *[""]*13]])
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def write(self, rows, header=HEADER):
        with self.source.open("w", newline="") as f:
            csv.writer(f).writerows([header, *rows])

    def build(self):
        out = self.root/"data"
        report = build(self.source, out)
        config = patch.multiple(main, DB=out/"mixlab.duckdb", STYLE_DB=out/"mixlab_v87.duckdb")
        config.start()
        self.addCleanup(config.stop)
        return out, report

    def test_build_is_honest_about_bad_rows(self):
        out, report = self.build()
        self.assertEqual((report["sourceRows"], report["tracks"], report["withBpmAndKey"]), (6, 4, 3))
        with duckdb.connect(str(out/"mixlab.duckdb"), read_only=True) as db:
            self.assertEqual(db.execute("SELECT bpm, musical_key, energy FROM tracks WHERE track_id='bad'").fetchone(),
                             (None, None, None))
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ready", "tracks": 4})
        with self.assertRaises(ValueError):
            build(self.source, out)  # never overwrites

    def test_missing_required_column_creates_nothing(self):
        self.write([["s1", "Alpha"]], ["id", "name"])
        with self.assertRaisesRegex(ValueError, "artists, bpm"):
            build(self.source, self.root/"none")
        self.assertFalse(list((self.root/"none").glob("*.duckdb")))

    def test_import_to_recommendation(self):
        self.build()
        # What the Spotify import provides: identity, no tempo or key.
        imported = [dict(spotifyId=i, name=n) for i, n in
                    (("s1", "Alpha — One"), ("s2", "Beta, Part 2 — Two"), ("s3", "Gamma — Three"), ("zz", "Unlisted — Nobody"))]
        found = self.client.post("/api/metadata", json={"ids": [t["spotifyId"] for t in imported]}).json()
        self.assertEqual((found["matched"], found["requested"]), (3, 4))
        facts = {t["spotifyId"]: t for t in found["tracks"]}
        tracks = [{**t, **{k: v for k, v in facts.get(t["spotifyId"], {}).items() if k in ("bpm", "key", "energy", "danceability")}}
                  for t in imported]
        body = dict(scope="playlist", seed=tracks[0], tracks=tracks[1:])
        with patch.object(audio_api, "library", return_value={"tracks": []}):
            response = self.client.post("/api/recommendations", json=body)
        self.assertEqual(response.status_code, 200)
        rows = response.json()["recommendations"]
        self.assertEqual({r["spotifyId"] for r in rows}, {"s2", "s3"})  # the unknown track is not guessed at
        for r in rows:
            self.assertEqual(r["assessment"]["transition"]["status"], "metadata_only")
        for style in ("legacy", "similar"):
            with patch.object(audio_api, "library", return_value={"tracks": []}):
                catalog = self.client.post("/api/recommendations", json=dict(scope="catalog", id="s1", style=style))
            self.assertEqual(catalog.status_code, 200, catalog.text)
            self.assertTrue(catalog.json()["recommendations"])
