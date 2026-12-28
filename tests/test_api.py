"""Deterministic HTTP contract tests. No real catalog or recordings required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import duckdb
from fastapi.testclient import TestClient

from backend import main


class CatalogApiTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "catalog.duckdb"
        with duckdb.connect(str(self.db)) as db:
            db.execute("""
                CREATE TABLE tracks(
                    track_id VARCHAR, track_name VARCHAR, artists VARCHAR,
                    bpm DOUBLE, musical_key INTEGER, musical_mode INTEGER,
                    energy DOUBLE, danceability DOUBLE, duration_ms INTEGER,
                    valence DOUBLE, acousticness DOUBLE, instrumentalness DOUBLE,
                    speechiness DOUBLE, liveness DOUBLE, loudness DOUBLE
                )
            """)
            rows = [
                ("seed", "Alpha Tune", "Band One", 120, 0, 1),
                ("normal", "Beta Tune", "Band Two", 120, 0, 1),
                ("half", "Gamma Tune", "Band Three", 60, 0, 1),
                ("wrong", "Delta Tune", "Band Four", 160, 5, 0),
                ("unknown", "Unknown Tune", "Band Five", 120, -1, 1),
                ("bad-mode", "Mode Tune", "Band Six", 120, 0, -1),
                ("bad-bpm", "Tempo Tune", "Band Seven", None, 0, 1),
                ("null-key", "Null Tune", "Band Eight", 120, None, 1),
            ]
            db.executemany(
                "INSERT INTO tracks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(*row, .5, .5, 180000, .5, .2, .1, .1, .1, -8) for row in rows],
            )
        config = patch.multiple(main, DB=self.db, STYLE_DB=self.db)
        config.start()
        self.addCleanup(config.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_camelot_complete_mapping_and_unknown_values(self):
        for mode, expected in [(1, main.MAJOR), (0, main.MINOR)]:
            self.assertEqual([main.camelot(k, mode) for k in range(12)], expected)
        for key, mode in [(-1, 1), (12, 1), (None, 1), (0, -1), (0, 2),
                          (0, None), (1.5, 1), (float("nan"), 1)]:
            with self.subTest(key=key, mode=mode):
                self.assertEqual(main.camelot(key, mode), "")
        self.assertEqual(main.harmonic("", "8B"), 0)
        self.assertEqual(main.harmonic("12A", "1A"), .9)

    def test_health_and_metadata(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ready", "tracks": 8})
        response = self.client.post("/api/metadata", json={"ids": ["seed", "unknown", "bad-mode", "null-key"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({r["spotifyId"]: r["key"] for r in response.json()["tracks"]},
                         {"seed": "8B", "unknown": "", "bad-mode": "", "null-key": ""})

    def test_search_preserves_unknown_key(self):
        response = self.client.get("/api/search", params={"q": "Unknown Tune"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["tracks"][0]["key"], "")

    def test_recommendation_valid_seed_normal_and_half_time(self):
        response = self.client.get("/api/recommend", params={"id": "seed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({r["spotifyId"]: r["timing"] for r in response.json()["recommendations"]},
                         {"normal": "Normal", "half": "Double-time"})

    def test_invalid_seed_metadata_is_rejected(self):
        for seed in ("unknown", "bad-mode", "null-key", "bad-bpm"):
            with self.subTest(seed=seed):
                response = self.client.get("/api/recommend", params={"id": seed})
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/api/recommend?id=not-found").status_code, 404)

    def test_profile_and_personalized(self):
        payload = {"tracks": [{"spotifyId": "seed"}]}
        profile = self.client.post("/api/profile", json=payload)
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["matchedTracks"], 1)
        response = self.client.post("/api/recommend/personalized", json={**payload, "id": "seed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({r["spotifyId"] for r in response.json()["recommendations"]}, {"normal", "half"})

    def test_missing_catalog_returns_503_without_creating_database(self):
        absent = self.root / "absent.duckdb"
        with patch.object(main, "DB", absent):
            for endpoint in ("/api/health", "/api/search?q=alpha", "/api/recommend?id=seed"):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"], "Catalog unavailable")
            response = self.client.post("/api/metadata", json={"ids": ["seed"]})
            self.assertEqual(response.status_code, 503)
        self.assertFalse(absent.exists())

    def test_missing_style_catalog_isolated_from_legacy(self):
        with patch.object(main, "STYLE_DB", self.root / "missing.duckdb"):
            self.assertEqual(self.client.get("/api/recommend?id=seed").status_code, 200)
            self.assertEqual(self.client.get("/api/recommend?id=seed&style=similar").status_code, 503)
            payload = {"tracks": [{"spotifyId": "seed"}]}
            self.assertEqual(self.client.post("/api/profile", json=payload).status_code, 503)
            self.assertEqual(self.client.post("/api/recommend/personalized", json={**payload, "id": "seed"}).status_code, 503)

    def test_health_rejects_incompatible_schema(self):
        bad = self.root / "bad.duckdb"
        with duckdb.connect(str(bad)) as db:
            db.execute("CREATE TABLE tracks(unrelated INTEGER)")
        with patch.object(main, "DB", bad):
            with self.assertLogs("backend.database", level="ERROR"):
                response = self.client.get("/api/health")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"], "Catalog unavailable")

    def test_unified_catalog_preserves_legacy_order_and_scores(self):
        legacy=self.client.get("/api/recommend?id=seed").json()
        response=self.client.post("/api/recommendations",json={"scope":"catalog","id":"seed"})
        self.assertEqual(response.status_code,200)
        data=response.json()
        self.assertEqual(data["contractVersion"],"1.0")
        self.assertEqual(data["scope"],"catalog")
        self.assertEqual([(r["spotifyId"],r["score"],r["rankScore"]) for r in data["recommendations"]],
                         [(r["spotifyId"],r["score"],r["rankScore"]) for r in legacy["recommendations"]])
        for r in data["recommendations"]:
            a=r["assessment"]
            self.assertEqual(a["scoreBasis"],"metadata_heuristic")
            self.assertEqual(a["compatibilityScore"],r["score"])
            self.assertEqual(a["rankScore"],r["rankScore"])
            self.assertFalse(a["transition"]["rendered"])

    def test_unified_personalized_parity(self):
        legacy={"id":"seed","tracks":[{"spotifyId":"seed"}],"style":"similar","strength":.25}
        old=self.client.post("/api/recommend/personalized",json=legacy)
        new=self.client.post("/api/recommendations",json={**legacy,"scope":"catalog"})
        self.assertEqual(old.status_code,200)
        self.assertEqual(new.status_code,200)
        self.assertEqual([(r["spotifyId"],r["rankScore"]) for r in new.json()["recommendations"]],
                         [(r["spotifyId"],r["rankScore"]) for r in old.json()["recommendations"]])
        self.assertTrue(all(r["assessment"]["engine"]=="catalog_personalized" for r in new.json()["recommendations"]))

    def test_unified_catalog_rejects_mismatched_seed(self):
        response=self.client.post("/api/recommendations",json={"scope":"catalog","id":"seed",
             "seed":{"name":"Different — Artist","spotifyId":"different","bpm":120,"key":"8B"}})
        self.assertEqual(response.status_code,422)
