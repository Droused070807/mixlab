"""Local-audio HTTP contracts with synthetic silence and analysis metadata."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave

from fastapi.testclient import TestClient

from backend import audio_api, main


class AudioApiTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        inputs = self.root / "input"
        analysis = self.root / "analysis"
        inputs.mkdir()
        analysis.mkdir()
        config = patch.multiple(audio_api, INPUT=inputs, ANALYSIS=analysis)
        config.start()
        self.addCleanup(config.stop)
        self.a, self.b = "a" * 64, "b" * 64
        for key in (self.a, self.b):
            filename = key + ".wav"
            with wave.open(str(inputs / filename), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", ""))
                stream.writeframes(bytes(40 * 8000 * 2))
            item = {
                "audioId": key, "filename": filename, "title": key[:1],
                "artist": "Fixture", "duration": 40, "version": "fixture",
                "tempo": {"spanBpm": 120}, "pitch": {"chromaMean": [1, 0, 0] * 4},
                "beats": [i * .5 for i in range(81)],
                "waveform": {"max": [.1], "min": [-.1]},
                "features": {
                    "frameStepSeconds": .05, "rms": [.1] * 1000,
                    "onsetStrength": ([1] + [0] * 9) * 100,
                    "frequencyBands": {k: [.2] * 1000 for k in
                                       ("bass", "lowMid", "mid", "highMid", "high")},
                },
            }
            (analysis / (key + ".json")).write_text(json.dumps(item))
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_library_analysis_and_stream(self):
        library = self.client.get("/api/audio/library")
        self.assertEqual(library.status_code, 200)
        self.assertEqual(library.json()["count"], 2)
        analysis = self.client.get(f"/api/audio/analysis/{self.a}")
        self.assertEqual(analysis.status_code, 200)
        self.assertEqual(analysis.json()["audioId"], self.a)
        stream = self.client.get(f"/api/audio/stream/{self.a}")
        self.assertEqual(stream.status_code, 200)
        self.assertEqual(stream.headers["content-type"], "audio/wav")
        self.assertEqual(stream.content[:4], b"RIFF")

    def test_invalid_and_missing_recordings(self):
        self.assertEqual(self.client.get("/api/audio/analysis/bad").status_code, 400)
        self.assertEqual(self.client.get(f"/api/audio/analysis/{'c' * 64}").status_code, 404)

    def test_directional_plan_and_same_recording_rejection(self):
        response = self.client.get(f"/api/audio/transition/{self.a}/{self.b}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ratio"], 1)
        self.assertFalse(response.json()["approved"])
        self.assertEqual(self.client.get(f"/api/audio/transition/{self.a}/{self.a}").status_code, 422)

    def test_matches_and_missing_renderer(self):
        response = self.client.post(f"/api/audio/matches/{self.a}", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["audioId"], self.b)
        with patch.dict("os.environ", {"MIXLAB_AUDIO_PYTHON": str(self.root / "absent")}):
            response = self.client.post(f"/api/audio/transition/{self.a}/{self.b}/SMOOTH")
            self.assertEqual(response.status_code, 503)

    def test_resolve_without_catalog_and_nested_recordings(self):
        old=audio_api.INPUT/(self.a+".wav")
        nested=audio_api.INPUT/"album"; nested.mkdir()
        new=nested/old.name
        old.rename(new)
        analysis=audio_api.ANALYSIS/(self.a+".json")
        item=json.loads(analysis.read_text())
        item.update(filename="album/"+new.name, isrc="USABC2600001",
                    fileSize=new.stat().st_size, fileMtimeNs=new.stat().st_mtime_ns)
        analysis.write_text(json.dumps(item))
        payload={"tracks":[{"spotifyId":"fixture","title":"a","artists":"Fixture","duration":40,"isrc":item["isrc"]},
                            {"spotifyId":"other","title":"b","artists":"Fixture","duration":40},
                            {"spotifyId":"missing","title":"other","artists":"Fixture","duration":40}]}
        response=self.client.post("/api/audio/resolve",json=payload)
        self.assertEqual(response.status_code,200)
        self.assertEqual([r["status"] for r in response.json()["results"]],["linked","candidate","unavailable"])
        self.assertEqual(self.client.get(f"/api/audio/stream/{self.a}").status_code,200)
        new.write_bytes(b"changed")
        self.assertEqual(self.client.get(f"/api/audio/stream/{self.a}").status_code,409)

    def test_resolution_rejects_invalid_explicit_id(self):
        response=self.client.post("/api/audio/resolve",json={"tracks":[{"audioId":"../bad"}]})
        self.assertEqual(response.status_code,422)

    def test_nested_path_cannot_escape_configured_root(self):
        analysis=audio_api.ANALYSIS/(self.a+".json")
        item=json.loads(analysis.read_text())
        item["filename"]="../outside.wav"
        analysis.write_text(json.dumps(item))
        self.assertEqual(self.client.get(f"/api/audio/stream/{self.a}").status_code,400)

    def test_unified_audio_adapter_preserves_ranking(self):
        legacy=self.client.post(f"/api/audio/matches/{self.a}",json={}).json()
        response=self.client.post("/api/recommendations",json={"scope":"audio","audioId":self.a})
        self.assertEqual(response.status_code,200)
        rows=response.json()["recommendations"]
        self.assertEqual([(r["audioId"],r.get("score"),r["eligible"]) for r in rows],
                         [(r["audioId"],r.get("score"),r["eligible"]) for r in legacy])
        self.assertEqual(rows[0]["assessment"]["transition"]["status"],"plan_available")
        self.assertFalse(rows[0]["assessment"]["transition"]["rendered"])

    def test_playlist_linked_audio_reports_plan_not_render(self):
        body={"scope":"playlist","seed":{"name":"a — Fixture","audioId":self.a,"bpm":120,"key":"8A"},
              "tracks":[{"name":"b — Fixture","audioId":self.b,"bpm":120,"key":"8A"}]}
        response=self.client.post("/api/recommendations",json=body)
        self.assertEqual(response.status_code,200)
        assessment=response.json()["recommendations"][0]["assessment"]
        self.assertEqual(assessment["scoreBasis"],"metadata_heuristic")
        self.assertEqual(assessment["transition"]["status"],"plan_available")
        self.assertFalse(assessment["transition"]["rendered"])
