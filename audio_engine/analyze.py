import argparse
import hashlib
import json
import time
import tempfile
from pathlib import Path

import librosa
import mutagen
import numpy as np
from scipy import signal
from audio_engine.library import input_root, analysis_root, files_in, normalize_isrc

VERSION = "9.1a"
SR = 22050
HOP = 512
FRAME = 2048

ROOT = Path(__file__).resolve().parents[1]
INPUT = input_root()
OUTPUT = analysis_root()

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
        try:
            return (tags.get(name) or [None])[0]
        except (KeyError, ValueError):
            return None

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
        "isrc": normalize_isrc(get("isrc")),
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
    path = path.resolve()
    relative = path.relative_to(INPUT.resolve()).as_posix()
    stat = path.stat()
    file_info = {"filename": relative, "fileSize": stat.st_size, "fileMtimeNs": stat.st_mtime_ns}
    audio_id = fingerprint(path)

    destination = OUTPUT / f"{audio_id}.json"

    if destination.exists():
        try:
            cached = json.loads(destination.read_text())

            if cached.get("version") == VERSION:
                # Refresh the location and tags even when signal features are cached.
                updated = {**cached, **metadata(path), **file_info}
                if path.stat().st_mtime_ns != stat.st_mtime_ns or path.stat().st_size != stat.st_size:
                    raise ValueError("Audio changed during analysis")
                if updated != cached:
                    save_analysis(destination, updated)
                print("CACHE HIT:", path.name)
                return updated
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
        **file_info,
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

    if path.stat().st_mtime_ns != stat.st_mtime_ns or path.stat().st_size != stat.st_size:
        raise ValueError("Audio changed during analysis")
    save_analysis(destination, result)
    return result


def save_analysis(destination, result):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(result, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", help="Analyze one relative path inside the configured library")
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--watch", action="store_true", help="Watch only the configured local library")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if args.interval < 5:
        parser.error("--interval must be at least 5 seconds")
    if not INPUT.is_dir():
        parser.error("Configured audio library does not exist")
    if args.file:
        path = (INPUT / args.file).resolve()
        if Path(args.file).is_absolute() or not path.is_relative_to(INPUT) or path.suffix.lower() not in SUPPORTED:
            parser.error("File must be inside the configured library")
        result = analyze(path)
        print(json.dumps({"audioId": result["audioId"]}), flush=True)
        return
    seen = {}
    while True:
        failures = scan(args.synthetic, seen)
        if not args.watch:
            if failures:
                raise SystemExit(1)
            return
        time.sleep(args.interval)


def scan(synthetic, seen):
    files = [p for p in files_in(INPUT) if synthetic or p.name != "test_120bpm.wav"]
    # A watcher only hashes/analyzes new or changed files.
    current = set(files)
    if any(path not in current for path in seen):
        # A duplicate recording may have pointed the cache to a deleted path.
        seen.clear()

    failures = attempted = 0

    for path in files:
        try:
            stat = path.stat()
            if seen.get(path) == (stat.st_size, stat.st_mtime_ns):
                continue
            attempted += 1
            result = analyze(path)
            seen[path] = (result["fileSize"], result["fileMtimeNs"])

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

    if attempted or failures:
        print(f"\nAnalyzed: {max(0, attempted - failures)}/{attempted}")

    return failures


if __name__ == "__main__":
    main()
