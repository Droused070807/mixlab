import argparse
import hashlib
import json
import time
from pathlib import Path

import librosa
import mutagen
import numpy as np
from scipy import signal

VERSION = "9.1a"
SR = 22050
HOP = 512
FRAME = 2048

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "research/audio/input"
OUTPUT = ROOT / "research/audio/analysis"

SUPPORTED = {".mp3", ".wav", ".flac", ".m4a"}

NOTES = [
    "C", "C#", "D", "D#", "E", "F",
    "F#", "G", "G#", "A", "A#", "B"
]


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def values(x, decimals=5):
    return np.round(
        np.asarray(x, dtype=float), decimals
    ).tolist()


def metadata(path):
    tags = mutagen.File(path, easy=True)

    def get(name):
        if tags is None:
            return None
        return (tags.get(name) or [None])[0]

    artist = get("artist")
    title = get("title")
    parts = path.stem.split(" - ", 1)

    return {
        "title": title or (
            parts[1] if len(parts) == 2 else path.stem
        ),
        "artist": artist or (
            parts[0] if len(parts) == 2 else "Unknown"
        ),
        "album": get("album"),
        "titleSource": "tag" if title else "filename",
        "artistSource": "tag" if artist else "filename",
    }


def waveform(y, bins=1800):
    chunks = np.array_split(y, min(bins, len(y)))

    return {
        "min": values([np.min(c) for c in chunks]),
        "max": values([np.max(c) for c in chunks]),
        "rms": values([
            np.sqrt(np.mean(c ** 2)) for c in chunks
        ]),
        "startSeconds": values([
            i / SR for i in np.cumsum(
                [0] + [len(c) for c in chunks[:-1]]
            )
        ]),
    }


def frequency_bands(y):
    spectrum = np.abs(librosa.stft(
        y, n_fft=FRAME, hop_length=HOP
    )) ** 2

    frequencies = librosa.fft_frequencies(
        sr=SR, n_fft=FRAME
    )

    bands = {
        "bass": (20, 250),
        "lowMid": (250, 500),
        "mid": (500, 2000),
        "highMid": (2000, 5000),
        "high": (5000, SR / 2),
    }

    total = spectrum.sum(axis=0)
    output = {}

    for name, (low, high) in bands.items():
        mask = (frequencies >= low) & (frequencies < high)
        power = spectrum[mask].sum(axis=0)

        ratio = np.divide(
            power, total,
            out=np.zeros_like(power),
            where=total > 1e-12
        )

        output[name] = values(ratio)

    return output


def analyze(path):
    start = time.perf_counter()
    audio_id = fingerprint(path)

    destination = OUTPUT / f"{audio_id}.json"

    if destination.exists():
        try:
            cached = json.loads(destination.read_text())

            if cached.get("version") == VERSION:
                print("CACHE HIT:", path.name)
                return cached
        except (ValueError, OSError):
            pass

    print("ANALYZING:", path.name, flush=True)

    y, sr = librosa.load(
        path, sr=SR, mono=True
    )

    if not len(y) or not np.all(np.isfinite(y)):
        raise ValueError("Invalid decoded audio")

    duration = len(y) / sr

    if np.max(np.abs(y)) < 1e-7:
        raise ValueError("Silent audio")

    onset = librosa.onset.onset_strength(
        y=y, sr=sr, hop_length=HOP
    )

    tempo, beats = librosa.beat.beat_track(
        onset_envelope=onset,
        sr=sr,
        hop_length=HOP
    )

    tempo = float(np.asarray(tempo).reshape(-1)[0])

    beat_times = librosa.frames_to_time(
        beats, sr=sr, hop_length=HOP
    )

    intervals = np.diff(beat_times)

    interval_bpm = (
        float(60 / np.median(intervals))
        if len(intervals) else None
    )

    # Estimate tempo across the entire detected beat span.
    span_bpm = (
        float(60 * (len(beat_times) - 1) /
              (beat_times[-1] - beat_times[0]))
        if len(beat_times) > 1 else None
    )

    rms = librosa.feature.rms(
        y=y, frame_length=FRAME, hop_length=HOP
    )[0]

    centroid = librosa.feature.spectral_centroid(
        y=y, sr=sr, n_fft=FRAME, hop_length=HOP
    )[0]

    chroma = librosa.feature.chroma_stft(
        y=y, sr=sr, n_fft=FRAME, hop_length=HOP
    )

    pitch = chroma.mean(axis=1)

    result = {
        "version": VERSION,
        "audioId": audio_id,
        "filename": path.name,
        **metadata(path),
        "duration": round(duration, 5),
        "sampleRate": sr,
        "hopLength": HOP,
        "tempo": {
            "estimatedBpm": round(tempo, 4),
            "intervalBpm": interval_bpm,
            "spanBpm": span_bpm,
            "beatCount": len(beat_times),
            "firstBeat": (
                float(beat_times[0])
                if len(beat_times) else None
            ),
            "lastBeat": (
                float(beat_times[-1])
                if len(beat_times) else None
            ),
            "intervalStdSeconds": (
                float(np.std(intervals))
                if len(intervals) else None
            ),
        },
        "beats": values(beat_times),
        "waveform": waveform(y),
        "features": {
            "frameStepSeconds": HOP / sr,
            "rms": values(rms),
            "spectralCentroid": values(centroid, 2),
            "onsetStrength": values(onset),
            "frequencyBands": frequency_bands(y),
        },
        "pitch": {
            "dominantPitchClass": NOTES[int(np.argmax(pitch))],
            "chromaMean": values(pitch),
            "verifiedKey": None,
        },
        "analysisSeconds": round(
            time.perf_counter() - start, 3
        ),
    }

    OUTPUT.mkdir(parents=True, exist_ok=True)

    temporary = destination.with_suffix(".tmp")

    temporary.write_text(json.dumps(
        result, ensure_ascii=False,
        allow_nan=False, separators=(",", ":")
    ))

    temporary.replace(destination)

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()

    files = sorted(
        p for p in INPUT.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED
        and (
            args.synthetic
            or p.name != "test_120bpm.wav"
        )
    )

    if not files:
        raise SystemExit("No audio files found")

    failures = 0

    for path in files:
        try:
            result = analyze(path)

            print(json.dumps({
                "title": result["title"],
                "artist": result["artist"],
                "duration": result["duration"],
                "tempo": result["tempo"],
                "waveformBins": len(
                    result["waveform"]["max"]
                ),
                "featureFrames": len(
                    result["features"]["rms"]
                ),
                "dominantPitchClass": result["pitch"][
                    "dominantPitchClass"
                ],
                "analysisSeconds": result["analysisSeconds"],
            }, indent=2, ensure_ascii=False))

        except Exception as exc:
            failures += 1
            print("FAILED:", path.name, repr(exc))

    print(f"\nAnalyzed: {len(files) - failures}/{len(files)}")

    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
