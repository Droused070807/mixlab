"""Recording-specific metadata absent from the local discovery catalog.

Entries require a recording identifier. Do not match on title alone.
"""

VERIFIED_RECORDINGS = {
    "USAT22608971": {
        "title": "VOGUE (feat. Tame Impala & FKA twigs)",
        "artists": "Don Toliver, Tame Impala, FKA twigs",
        "bpm": 129.0,
        "key": "1A",
        "energy": None,
        "danceability": None,
        "source": "Beatport release metadata; local beat analysis",
        "reference": "https://www.beatport.com/track/vogue-feat-tame-impala-fka-twigs/31597334",
        "localBeatAnalysis": "research/audio/beat_recovery/vogue_metadata_check.json",
    }
}


def verified_track(spotify_id, isrc):
    recording = VERIFIED_RECORDINGS.get((isrc or "").upper())
    if not recording:
        return None
    return {
        **recording,
        "spotifyId": spotify_id,
        "catalogId": "verified:" + isrc.upper(),
    }
