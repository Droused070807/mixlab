import json
import time

import librosa
import numpy as np
from scipy.optimize import linear_sum_assignment

from audio_engine.analyze import INPUT, SR

ROOT = INPUT.parent / "beat_research"
SOURCE = ROOT / "resolution_benchmark.json"

HOPS = [256, 128]
WINDOWS = [.025, .050, .075]


def refine(beats, onset, sr, hop, window):
    times = np.arange(len(onset)) * hop / sr
    refined = beats.copy()

    for i, beat in enumerate(beats):
        lo = np.searchsorted(times, beat-window)
        hi = np.searchsorted(times, beat+window, side="right")

        if hi <= lo:
            continue

        region = onset[lo:hi]

        if np.max(region) <= 1e-8:
            continue

        candidate = times[lo+np.argmax(region)]

        if abs(candidate-beat) <= window:
            refined[i] = candidate

    if np.any(np.diff(refined) <= 0):
        raise ValueError("Invalid refined beat order")

    return refined


def metrics(beats):
    intervals = np.diff(beats)
    median = np.median(intervals)

    return {
        "beatCount": len(beats),
        "spanBpm": float(
            60*(len(beats)-1)/(beats[-1]-beats[0])
        ),
        "p95DeviationMs": float(
            np.percentile(abs(intervals-median),95)*1000
        ),
        "intervalStdMs": float(
            np.std(intervals)*1000
        ),
        "within25msPct": float(
            np.mean(abs(intervals-median)<=.025)*100
        )
    }


def ground_truth(beats):
    truth = np.arange(.5,30,.5)

    distances = np.abs(
        beats[:,None]-truth[None,:]
    )

    # One-to-one matching with unmatched-beat penalties.
    valid = distances <= .05
    cost = np.where(valid, distances, 100.0)

    rows, cols = linear_sum_assignment(cost)

    matched = distances[rows,cols]
    matched = matched[matched<=.05]

    return {
        "precision": len(matched)/len(beats),
        "recall": len(matched)/len(truth),
        "medianErrorMs": (
            float(np.median(matched)*1000)
            if len(matched) else None
        ),
        "p95ErrorMs": (
            float(np.percentile(matched,95)*1000)
            if len(matched) else None
        )
    }


def main():
    benchmark = json.loads(SOURCE.read_text())
    results = []

    for track in benchmark:
        path = INPUT / track["filename"]

        baseline = next(
            v for v in track["variants"]
            if v["hopLength"] == 512
        )

        beats = np.asarray(baseline["beats"])

        y, sr = librosa.load(
            path, sr=SR, mono=True
        )

        synthetic = path.name == "test_120bpm.wav"

        print("\n" + "="*75)
        print(path.name)

        base_metrics = metrics(beats)

        if synthetic:
            base_metrics["groundTruth"] = ground_truth(beats)

        print("BASELINE:", json.dumps(base_metrics))

        variants = []

        for hop in HOPS:
            start = time.perf_counter()

            onset = librosa.onset.onset_strength(
                y=y, sr=sr, hop_length=hop
            )

            runtime = time.perf_counter()-start

            for window in WINDOWS:
                refined = refine(
                    beats, onset, sr, hop, window
                )

                assert len(refined) == len(beats)
                assert refined[0] >= 0
                assert refined[-1] <= len(y)/sr

                shifts = np.abs(refined-beats)

                assert np.max(shifts) <= window+1e-8

                result = {
                    "hop": hop,
                    "windowMs": window*1000,
                    **metrics(refined),
                    "medianShiftMs": float(
                        np.median(shifts)*1000
                    ),
                    "maxShiftMs": float(
                        np.max(shifts)*1000
                    ),
                    "onsetRuntime": runtime
                }

                if synthetic:
                    result["groundTruth"] = ground_truth(
                        refined
                    )

                print(json.dumps(result))

                variants.append({
                    **result,
                    "beats": refined.tolist()
                })

        results.append({
            "filename": path.name,
            "baseline": base_metrics,
            "variants": variants
        })

    destination = ROOT / "refinement_benchmark.json"

    destination.write_text(json.dumps(
        results, indent=2, allow_nan=False
    ))

    print("\nSaved:", destination)
    print("Tracks:", len(results))
    print("Challengers:", sum(
        len(r["variants"]) for r in results
    ))
    print("Production modified: NO")
    print("V9.2A.1 COMPLETE")


if __name__ == "__main__":
    main()
