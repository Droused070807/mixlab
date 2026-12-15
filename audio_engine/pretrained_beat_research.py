import json
import time
import hashlib
from pathlib import Path
from collections import Counter

import numpy as np
import torch

from beat_this.inference import File2Beats

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "research/audio/input"
ANALYSIS = ROOT / "research/audio/analysis"
OUTPUT = ROOT / "research/audio/beat_research"

OUTPUT.mkdir(parents=True, exist_ok=True)

torch.set_num_threads(4)


def fingerprint(path):
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)

    return h.hexdigest()


def grid_metrics(beats):
    intervals = np.diff(beats)

    if len(intervals) == 0:
        raise ValueError("Insufficient beats")

    median = np.median(intervals)

    return {
        "beatCount": len(beats),
        "firstBeat": float(beats[0]),
        "lastBeat": float(beats[-1]),
        "medianBpm": float(60/median),
        "spanBpm": float(
            60*(len(beats)-1)/(beats[-1]-beats[0])
        ),
        "intervalStdMs": float(
            np.std(intervals)*1000
        ),
        "p95DeviationMs": float(
            np.percentile(
                abs(intervals-median),95
            )*1000
        )
    }


def match_events(a, b, tolerance=.05):
    a = np.asarray(a)
    b = np.asarray(b)

    i = j = 0
    errors = []

    while i < len(a) and j < len(b):
        delta = a[i]-b[j]

        if abs(delta) <= tolerance:
            errors.append(abs(delta))
            i += 1
            j += 1
        elif delta < 0:
            i += 1
        else:
            j += 1

    return {
        "matched": len(errors),
        "fractionOfA": len(errors)/max(len(a),1),
        "fractionOfB": len(errors)/max(len(b),1),
        "medianDifferenceMs": (
            float(np.median(errors)*1000)
            if errors else None
        ),
        "p95DifferenceMs": (
            float(np.percentile(errors,95)*1000)
            if errors else None
        )
    }


def bar_metrics(beats, downbeats):
    if len(downbeats) < 2:
        return {"completeBars": 0}

    nearest = [
        int(np.argmin(abs(beats-d)))
        for d in downbeats
    ]

    alignment = np.abs(
        beats[nearest]-downbeats
    )

    counts = np.diff(nearest)
    durations = np.diff(downbeats)

    return {
        "completeBars": len(counts),
        "beatsPerBarDistribution": {
            str(k): int(v)
            for k,v in Counter(counts.tolist()).items()
        },
        "fourBeatBarPct": float(
            np.mean(counts==4)*100
        ),
        "medianBarDuration": float(
            np.median(durations)
        ),
        "maxDownbeatAlignmentErrorMs": float(
            np.max(alignment)*1000
        )
    }


def main():
    print("Loading Beat This! final0...", flush=True)

    model = File2Beats(
        checkpoint_path="final0",
        device="cpu",
        dbn=False
    )

    results = []

    files = sorted(
        p for p in INPUT.iterdir()
        if p.is_file()
        and p.suffix.lower() in {
            ".mp3", ".wav", ".flac", ".m4a"
        }
    )

    for path in files:
        print("\n" + "="*70)
        print(path.name, flush=True)

        start = time.perf_counter()

        beats, downbeats = model(str(path))

        runtime = time.perf_counter()-start

        beats = np.asarray(beats,dtype=float)
        downbeats = np.asarray(downbeats,dtype=float)

        assert np.all(np.isfinite(beats))
        assert np.all(np.isfinite(downbeats))
        assert np.all(np.diff(beats)>0)
        assert np.all(np.diff(downbeats)>0)
        assert np.all(beats>=0)
        assert np.all(downbeats>=0)

        audio_id = fingerprint(path)

        result = {
            "audioId": audio_id,
            "filename": path.name,
            "model": "beat-this-final0",
            "device": "cpu",
            "runtimeSeconds": runtime,
            "metrics": grid_metrics(beats),
            "downbeatCount": len(downbeats),
            "barMetrics": bar_metrics(
                beats, downbeats
            ),
            "beats": beats.tolist(),
            "downbeats": downbeats.tolist()
        }

        print("\nPRETRAINED BEAT METRICS")
        print(json.dumps(
            result["metrics"], indent=2
        ))

        print("\nBAR METRICS")
        print(json.dumps(
            result["barMetrics"], indent=2
        ))

        print("Downbeats:",len(downbeats))
        print("First 12 beats:",np.round(beats[:12],3))
        print("First 12 downbeats:",
              np.round(downbeats[:12],3))

        original_path = ANALYSIS / f"{audio_id}.json"

        if original_path.exists():
            original = json.loads(
                original_path.read_text()
            )

            original_beats = np.asarray(
                original["beats"]
            )

            duration = original["duration"]

            assert np.all(beats<=duration+.05)
            assert np.all(downbeats<=duration+.05)

            result["librosa"] = grid_metrics(
                original_beats
            )

            result["agreement50ms"] = match_events(
                beats, original_beats, .05
            )

            result["agreement100ms"] = match_events(
                beats, original_beats, .10
            )

            print("\nLIBROSA BASELINE")
            print(json.dumps(
                result["librosa"], indent=2
            ))

            print("\nAGREEMENT WITH LIBROSA")
            print("50ms:",json.dumps(
                result["agreement50ms"]
            ))
            print("100ms:",json.dumps(
                result["agreement100ms"]
            ))

        if path.name == "test_120bpm.wav":
            truth = np.arange(.5,30,.5)

            result["syntheticValidation"] = (
                match_events(beats, truth, .05)
            )

            print("\nSYNTHETIC VALIDATION")
            print(json.dumps(
                result["syntheticValidation"],
                indent=2
            ))

        print("\nInference seconds:",round(runtime,3))

        results.append(result)

    destination = OUTPUT / "pretrained_beat_benchmark.json"

    destination.write_text(json.dumps(
        results, indent=2, allow_nan=False
    ))

    print("\nSaved:",destination)
    print("Tracks:",len(results))
    print("Production modified: NO")
    print("V9.2B.4 PRETRAINED BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
