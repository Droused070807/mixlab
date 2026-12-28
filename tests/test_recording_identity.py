from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase

from audio_engine.library import files_in, normalize_isrc
from backend.recording_identity import RecordingIndex

BASE = {"title": "Fixture Tune", "artist": "Example Artist", "duration": 180,
        "audioId": "a"*64, "isrc": "USABC2600001"}
QUERY = {"spotifyId": "fixture", "title": "Fixture Tune", "artists": "Example Artist",
         "duration": 180, "isrc": "USABC2600001"}


class IdentityTests(TestCase):
    def test_source_qualified_id_and_isrc(self):
        result = RecordingIndex([BASE]).resolve(QUERY)
        self.assertEqual(result["sourceId"], "spotify:fixture")
        self.assertEqual(result["recordingId"], "isrc:USABC2600001")
        another = RecordingIndex([BASE]).resolve({**QUERY,"spotifyId":"another"})
        self.assertEqual(another["recordingId"],result["recordingId"])
        self.assertNotEqual(another["sourceId"],result["sourceId"])
        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["audioId"], BASE["audioId"])
        self.assertEqual(result["method"], "isrc_metadata")
        self.assertEqual(normalize_isrc("us-abc-26-00001"), BASE["isrc"])
        self.assertEqual(normalize_isrc("unknown"), "")

    def test_metadata_candidate_is_not_linked(self):
        result = RecordingIndex([{**BASE,"isrc":""}]).resolve(QUERY)
        self.assertEqual(result["status"], "candidate")
        self.assertIsNone(result["audioId"])
        self.assertEqual(result["candidateAudioIds"], [BASE["audioId"]])

    def test_remix_duration_artist_and_isrc_conflicts(self):
        for change in ({"title":"Fixture Tune (Remix)"}, {"duration":210},
                       {"artist":"Different Artist"}, {"isrc":"USABC2600002"}):
            with self.subTest(change=change):
                result = RecordingIndex([{**BASE,**change}]).resolve(QUERY)
                self.assertNotEqual(result["status"], "linked")
                self.assertIsNone(result["audioId"])

    def test_distinct_files_sharing_isrc_remain_ambiguous(self):
        result = RecordingIndex([BASE,{**BASE,"audioId":"b"*64}]).resolve(QUERY)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(len(result["candidateAudioIds"]), 2)
        self.assertIsNone(result["audioId"])

    def test_explicit_unavailable_does_not_silently_fallback(self):
        result = RecordingIndex([BASE]).resolve({**QUERY,"audioId":"b"*64})
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["audioId"])
        result = RecordingIndex([BASE]).resolve({**QUERY,"audioId":BASE["audioId"]})
        self.assertEqual(result["method"], "explicit_audio_id")

    def test_empty_library(self):
        self.assertEqual(RecordingIndex([]).resolve(QUERY)["status"], "unavailable")

    def test_folder_recursion_and_external_symlink_exclusion(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            root=folder/"library"; root.mkdir()
            nested=root/"album"; nested.mkdir()
            clip=nested/"fixture.wav"; clip.write_bytes(b"fixture")
            (root/"notes.txt").write_text("ignore")
            outside=folder/"outside.wav"; outside.write_bytes(b"fixture")
            (root/"escape.wav").symlink_to(outside)
            (root/"escape-dir").symlink_to(folder, target_is_directory=True)
            self.assertEqual(list(files_in(root)),[clip])

    def test_linked_audio_metadata_does_not_invent_a_key(self):
        local={**BASE,"tempo":{"spanBpm":120.04},"pitch":{"dominantPitchClass":"C"}}
        result=RecordingIndex([local]).resolve(QUERY)
        self.assertEqual(result["metadata"]["bpm"],120.04)
        self.assertIsNone(result["metadata"]["key"])
        candidate=RecordingIndex([{**local,"isrc":""}]).resolve(QUERY)
        self.assertNotIn("metadata",candidate)
