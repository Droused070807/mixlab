import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import main, audio_api
from backend.mix_score import playlist_rank
from backend.recommendations import metadata_transition, audio_rows

FIXTURE=json.loads((Path(__file__).parent/"fixtures"/"playlist_rank.json").read_text())


class UnifiedTests(TestCase):
    def setUp(self):
        self.client=TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_shared_playlist_fixture(self):
        rows=playlist_rank(FIXTURE["seed"],FIXTURE["tracks"],FIXTURE["tolerance"])
        self.assertEqual([[r["spotifyId"],r["score"],r["timing"]] for r in rows],FIXTURE["expected"])
        self.assertEqual(next(r for r in rows if r["spotifyId"]=="unknown")["missingComponents"],["Energy","Danceability"])

    def test_playlist_metadata_without_catalog_or_audio(self):
        with patch.object(audio_api,"library",return_value={"tracks":[]}):
            response=self.client.post("/api/recommendations",json={"scope":"playlist",
                **{k:FIXTURE[k] for k in ("seed","tracks","tolerance")}})
        self.assertEqual(response.status_code,200)
        data=response.json()
        self.assertEqual([[r["spotifyId"],r["score"],r["timing"]] for r in data["recommendations"]],FIXTURE["expected"])
        for r in data["recommendations"]:
            self.assertEqual(r["assessment"]["transition"]["status"],"metadata_only")
            self.assertFalse(r["assessment"]["transition"]["rendered"])
            self.assertEqual(r["assessment"]["preferenceScope"],"none")

    def test_missing_seed_key_and_invalid_scope(self):
        self.assertEqual(self.client.post("/api/recommendations",json={"scope":"no"}).status_code,422)
        body={"scope":"playlist","seed":{**FIXTURE["seed"],"key":""},"tracks":[]}
        self.assertEqual(self.client.post("/api/recommendations",json=body).status_code,422)

    def test_candidate_audio_never_promoted_to_feasible(self):
        linked={"status":"linked","audioId":"a"*64}
        candidate={"status":"candidate","candidateAudioIds":["b"*64]}
        with patch.object(audio_api,"prepare_pair") as plan:
            self.assertEqual(metadata_transition(linked,candidate).status,"review_required")
            plan.assert_not_called()

    def test_audio_contract_fallback_and_rejected_plan(self):
        legacy=[{"audioId":"a"*64,"score":80,"compatibilityScore":77,"eligible":True,
                 "engine":"classic","scores":{"Rhythm":80},"vote":"like","planStatus":"plan_available"},
                {"audioId":"b"*64,"eligible":False,"vote":"avoid","planStatus":"incompatible"}]
        rows=audio_rows(legacy,"hybrid")
        self.assertTrue(rows[0]["assessment"]["fallback"])
        self.assertEqual(rows[0]["assessment"]["compatibilityScore"],77)
        self.assertEqual(rows[0]["assessment"]["rankScore"],80)
        self.assertEqual(rows[0]["assessment"]["preferenceScope"],"symmetric_audio_pair")
        self.assertEqual(rows[1]["assessment"]["reasonCodes"],["symmetric_avoid","plan_rejected"])
        self.assertIsNone(rows[1]["assessment"]["rankScore"])
        self.assertFalse(rows[0]["assessment"]["transition"]["rendered"])
