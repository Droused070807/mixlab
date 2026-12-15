import hashlib
import json
import time
from pathlib import Path

import librosa
import numpy as np
import torch

from matplotlib import cm
from transformers import (
    DetrImageProcessor,
    DetrForObjectDetection,
)

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "research/audio/input"
OUTPUT = ROOT / "research/audio/beat_research"

MODEL_REVISION = "caca89ab48f3187a98beb0fdf782e7f0626dcad2"
PROCESSOR_REVISION = "1d5f47bd3bdd2c4bbfa585418ffe6da5028b4c0b"

BATCH_SIZE = 4
WINDOW = 355
PADDING = 266
STRIDE = 88.75
SR = 22050
HOP = 512

torch.set_num_threads(4)

print("Loading CUE-DETR processor...", flush=True)

processor = DetrImageProcessor.from_pretrained(
    "facebook/detr-resnet-50",
    revision=PROCESSOR_REVISION,
    token=False,
)

print("Loading CUE-DETR model...", flush=True)

model = DetrForObjectDetection.from_pretrained(
    "disco-eth/cue-detr",
    revision=MODEL_REVISION,
    use_safetensors=True,
    token=False,
).to("cpu").eval()

OUTPUT.mkdir(parents=True, exist_ok=True)

results = []

for path in sorted(INPUT.glob("*.mp3")):
    started = time.perf_counter()

    print("\n===== ANALYZING:", path.name, "=====", flush=True)

    y, sr = librosa.load(path, sr=SR)
    duration = len(y) / sr

    mel = librosa.feature.melspectrogram(
        y=y,
        sr=sr,
        n_fft=2048,
        hop_length=HOP,
    )

    db = librosa.power_to_db(mel, ref=np.max)
    arr = db[::-1]

    mapper = cm.ScalarMappable(cmap="viridis")
    mapper.set_clim(arr.min(), arr.max())

    image = mapper.to_rgba(
        arr, bytes=True
    )[:, :, :3]

    width = image.shape[1]
    count = int(np.floor((width + PADDING) / STRIDE))

    positions = []
    scores = []

    for start in range(0, count, BATCH_SIZE):
        images = []
        borders = []

        for i in range(start, min(start + BATCH_SIZE, count)):
            left = int(np.floor(i * STRIDE)) - PADDING
            right = left + WINDOW

            segment = image[
                :, max(0, left):min(width, right)
            ]

            segment = np.pad(
                segment,
                (
                    (0, 0),
                    (max(0, -left), max(0, right - width)),
                    (0, 0),
                ),
                mode="linear_ramp",
            )

            assert segment.shape[1] == WINDOW

            images.append(segment)
            borders.append(left)

        encoding = processor.preprocess(
            images,
            do_resize=False,
            return_tensors="pt",
        )

        with torch.inference_mode():
            predictions = model(
                pixel_values=encoding["pixel_values"]
            )

        processed = processor.post_process_object_detection(
            predictions,
            threshold=0.0,
            target_sizes=torch.tensor(
                [[128, WINDOW]] * len(images)
            ),
        )

        for prediction, left in zip(processed, borders):
            centers = (
                prediction["boxes"][:, 0]
                + prediction["boxes"][:, 2]
            ) / 2

            for center, score in zip(
                centers.tolist(),
                prediction["scores"].tolist(),
            ):
                seconds = (center + left) * HOP / SR

                if (
                    np.isfinite(seconds)
                    and np.isfinite(score)
                    and 0 <= seconds <= duration
                ):
                    positions.append(float(seconds))
                    scores.append(float(score))

        print(
            f"Windows: {min(start + BATCH_SIZE, count)}/{count}",
            flush=True,
        )

    # Experimental time-based suppression.
    # Keep raw model scores, not normalized confidence.
    ranked = sorted(
        zip(positions, scores),
        key=lambda x: x[1],
        reverse=True,
    )

    cues = []

    for seconds, score in ranked:
        if score < 0.5:
            break

        if all(
            abs(seconds - c["seconds"]) >= 4.0
            for c in cues
        ):
            cues.append({
                "seconds": round(seconds, 4),
                "modelScore": round(score, 6),
            })

    cues.sort(key=lambda c: c["seconds"])

    result = {
        "audioId": hashlib.sha256(
            path.read_bytes()
        ).hexdigest(),
        "filename": path.name,
        "duration": duration,
        "model": "disco-eth/cue-detr",
        "revision": MODEL_REVISION,
        "status": "EXPERIMENTAL",
        "minimumScore": 0.5,
        "minimumSeparationSeconds": 4.0,
        "windowCount": count,
        "runtimeSeconds": round(
            time.perf_counter() - started, 3
        ),
        "cues": cues,
    }

    results.append(result)

    print("\nDETECTED CUES:")

    for cue in cues:
        seconds = cue["seconds"]
        print(
            f"{int(seconds // 60)}:{seconds % 60:06.3f}"
            f" | score={cue['modelScore']:.4f}"
        )

    print("Total cues:", len(cues))
    print("Runtime:", result["runtimeSeconds"])

    output = OUTPUT / "cue_benchmark.json"

    output.write_text(
        json.dumps(results, indent=2, allow_nan=False)
    )

print("\n===== CUE RESEARCH COMPLETE =====")
print("Saved:", output)
print("Production modified: NO")
