"""Conservative links to analyzed local recordings. No remote audio access."""
from collections import defaultdict
import math
import re
import unicodedata

from audio_engine.library import normalize_isrc


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def artists(value):
    return frozenset(normalize(a) for a in re.split(r"[;,]", value or "") if normalize(a))


def duration_matches(a, b):
    return all(isinstance(n, (int, float)) and math.isfinite(n) and n > 0 for n in (a, b)) and abs(a-b) <= 2


def signature(item):
    return normalize(item.get("title")), artists(item.get("artists") or item.get("artist"))


def identity(item):
    """Stable source-qualified identifier; never hash a title into an identity."""
    if item.get("spotifyId"):
        return "spotify:" + item["spotifyId"]
    if item.get("catalogId"):
        return "catalog:" + item["catalogId"]
    if item.get("audioId"):
        return "audio:" + item["audioId"]
    code = normalize_isrc(item.get("isrc"))
    return "isrc:" + code if code else None


def available_metadata(record):
    tempo = record.get("tempo") or {}
    pitch = record.get("pitch") or {}
    bpm = tempo.get("spanBpm")
    if not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or not 0 < bpm <= 300:
        bpm = None
    key = pitch.get("verifiedKey")
    if not isinstance(key, str) or not re.fullmatch(r"(?:[1-9]|1[012])[AB]", key):
        key = None
    return {"bpm": bpm, "key": key, "bpmSource": "Local audio · estimated beat-grid BPM" if bpm else None,
            "keySource": "Local audio · verified key" if key else None}


class RecordingIndex:
    def __init__(self, records):
        self.by_id = {}
        self.by_isrc = defaultdict(list)
        self.by_signature = defaultdict(list)
        for record in records:
            audio_id = record["audioId"]
            if audio_id in self.by_id:
                continue
            self.by_id[audio_id] = record
            code = normalize_isrc(record.get("isrc"))
            if code:
                self.by_isrc[code].append(record)
            name, credits = signature(record)
            if name and credits and credits != {"unknown"}:
                self.by_signature[(name, credits)].append(record)

    def resolve(self, request):
        source_id = identity(request)
        code = normalize_isrc(request.get("isrc"))
        result = {"recordingId": "isrc:" + code if code else source_id,
                  "sourceId": source_id, "status": "unavailable",
                  "audioId": None, "candidateAudioIds": [], "method": None}
        explicit = request.get("audioId")
        if explicit:
            if explicit in self.by_id:
                return {**result, "status": "linked", "audioId": explicit, "method": "explicit_audio_id", "metadata": available_metadata(self.by_id[explicit])}
            return {**result, "method": "audio_id_not_available"}

        matches = self.by_isrc.get(code, []) if code else []
        if matches:
            # A matching ISRC is strong recording evidence, but not proof of
            # byte-identical audio; conflicting versions/lengths need review.
            good = [r for r in matches if signature(r) == signature(request) and
                    duration_matches(r.get("duration"), request.get("duration"))]
            ids = sorted(r["audioId"] for r in matches)
            if len(matches) == 1 and len(good) == 1:
                return {**result, "status": "linked", "audioId": ids[0], "method": "isrc_metadata", "metadata": available_metadata(good[0])}
            return {**result, "status": "ambiguous", "candidateAudioIds": ids, "method": "isrc_conflict"}

        matches = [r for r in self.by_signature.get(signature(request), [])
                   if duration_matches(r.get("duration"), request.get("duration"))
                   and not (code and normalize_isrc(r.get("isrc")) and code != normalize_isrc(r.get("isrc")))]
        ids = sorted(r["audioId"] for r in matches)
        if ids:
            return {**result, "status": "candidate" if len(ids) == 1 else "ambiguous",
                    "candidateAudioIds": ids, "method": "title_artist_duration"}
        return result
