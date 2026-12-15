import json
import random
import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

from audio_engine.transition_render_v3 import (
    decode, stretch, sample
)

ROOT = Path("research/audio")
BASE = ROOT / "beat_research"
OUTPUT = ROOT / "previews/automix_v4_techniques"

SR = 44100

OUTPUT.mkdir(parents=True, exist_ok=True)

evaluation = json.loads(
    (BASE / "automix_v3_evaluation.json").read_text()
)

selected = {
    r["mix"]: r["candidate"]
    for r in evaluation["results"]
    if r["mix"] in ["Mix_05", "Mix_16", "Mix_09"]
}

assert len(selected) == 3

MODES = [
    "SMOOTH",
    "BASS_SWAP",
    "LATE_HANDOFF",
    "EARLY_HANDOFF",
    "QUICK_CUT"
]

def prepare(c):
    a = decode(
        ROOT / "input" / c["outgoing"],
        c["outgoingAudioId"]
    )

    b = decode(
        ROOT / "input" / c["incoming"],
        c["incomingAudioId"]
    )

    a0, a1 = [
        sample(c[k]) for k in
        ["outgoingStart", "outgoingEnd"]
    ]

    b0, b1 = [
        sample(c[k]) for k in
        ["incomingStart", "incomingEnd"]
    ]

    assert 0 <= a0 < a1 <= len(a)
    assert 0 <= b0 < b1 <= len(b)

    n = a1-a0
    ratio = n/(b1-b0)

    incoming = stretch(
        b[b0:min(
            len(b),
            b1+sample(10/ratio)
        )],
        ratio
    )

    assert len(incoming) >= n

    return (
        a[max(0,a0-sample(10)):a0].copy(),
        a[a0:a1].copy(),
        incoming[:n],
        incoming[n:]
    )

def envelopes(x, start, end):
    t = np.clip(
        (x-start)/(end-start), 0, 1
    )

    return (
        np.cos(t*np.pi/2),
        np.sin(t*np.pi/2)
    )

def render(parts, mode):
    pre, a, b, post = parts

    x = np.linspace(
        0, 1, len(a)
    )[:, None]

    ga, gb = envelopes(x, 0, 1)

    if mode == "LATE_HANDOFF":
        ga, gb = envelopes(x, .60, 1.)

    elif mode == "EARLY_HANDOFF":
        ga, gb = envelopes(x, 0., .40)

    elif mode == "QUICK_CUT":
        # 150ms fade around midpoint.
        half = min(
            .49,
            .075/(len(a)/SR)
        )

        ga, gb = envelopes(
            x, .5-half, .5+half
        )

    if mode == "BASS_SWAP":
        sos = butter(
            4, 180,
            fs=SR,
            btype="lowpass",
            output="sos"
        )

        al = sosfiltfilt(sos, a, axis=0)
        bl = sosfiltfilt(sos, b, axis=0)

        la, lb = envelopes(x, .375, .625)

        mixed = (
            (a-al)*ga
            + (b-bl)*gb
            + al*la
            + bl*lb
        )

    else:
        mixed = a*ga + b*gb

    assert np.max(abs(mixed[0]-a[0])) < 1e-5
    assert np.max(abs(mixed[-1]-b[-1])) < 1e-5

    audio = np.concatenate([
        pre, mixed, post
    ]).astype(np.float32)

    edge = sample(.08)

    ramp = np.linspace(
        0, 1, edge
    )[:, None]

    audio[:edge] *= ramp
    audio[-edge:] *= ramp[::-1]

    assert np.isfinite(audio).all()

    return audio


def main():
    jobs = [
        (name, mode)
        for name in selected
        for mode in MODES
    ]

    random.Random(94).shuffle(jobs)

    manifest = []
    prepared = {
        name: prepare(c)
        for name, c in selected.items()
    }

    # Use identical gain within each candidate group.
    # Avoid giving a technique an unfair loudness boost.
    gains = {}

    for name, parts in prepared.items():
        peaks = [
            float(np.max(abs(render(parts, mode))))
            for mode in MODES
        ]

        gains[name] = min(
            1., .95/max(peaks)
        )

    for i, (name, mode) in enumerate(jobs, 1):
        audio = render(
            prepared[name], mode
        )

        audio *= gains[name]

        filename = f"Test_{i:02d}.wav"
        dest = OUTPUT / filename

        sf.write(
            dest, audio, SR,
            subtype="PCM_24"
        )

        saved, rate = sf.read(
            dest,
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert saved.shape == audio.shape
        assert np.isfinite(saved).all()
        assert np.max(abs(saved)) <= .95001

        manifest.append({
            "file": filename,
            "originalMix": name,
            "candidateId": selected[name]["candidateId"],
            "technique": mode,
            "duration": len(audio)/SR,
            "gain": gains[name],
            "peak": float(np.max(abs(saved))),
            "sha256": hashlib.sha256(
                dest.read_bytes()
            ).hexdigest()
        })

        print(
            f"PASS {i:02d}/15 | {filename}"
            f" | {len(audio)/SR:.2f}s"
        )

    key = BASE / "automix_v4_technique_key.json"

    key.write_text(json.dumps({
        "version": "9.4a",
        "status": "RESEARCH_ONLY",
        "seed": 94,
        "renders": manifest
    }, indent=2, allow_nan=False))

    (OUTPUT / "LISTENING_SHEET.txt").write_text(
        "Rate 1-5: Bad, Rough, Okay, Good, Seamless\n\n"
        + "\n".join(
            r["file"] + ": "
            for r in manifest
        )
    )

    print("\n===== TECHNIQUE EXPERIMENT COMPLETE =====")
    print("Previews:", len(manifest))
    print("Song combinations:", len(selected))
    print("Techniques:", len(MODES))
    print("Production modified: NO")
    print("Previous previews modified: NO")

if __name__ == "__main__":
    main()
