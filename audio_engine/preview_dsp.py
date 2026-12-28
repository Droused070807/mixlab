"""Stereo preview primitives shared with the offline renderers."""
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

SR = 44100


def sample(t):
    return round(t * SR)


def stretch(audio, ratio):
    if abs(ratio-1) < 1e-7:
        return audio.copy()

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "input.wav"
        dst = Path(tmp) / "output.wav"

        sf.write(
            src, audio, SR,
            subtype="FLOAT"
        )

        subprocess.run([
            "rubberband",
            "--fine",
            "--time", str(ratio),
            str(src), str(dst)
        ], check=True,
           stdout=subprocess.DEVNULL,
           stderr=subprocess.DEVNULL)

        result, rate = sf.read(
            dst,
            dtype="float32",
            always_2d=True
        )

        assert rate == SR
        assert result.shape[1] == 2
        assert np.isfinite(result).all()

    expected = round(len(audio)*ratio)

    assert abs(len(result)-expected) <= sample(.05)

    if len(result) > expected:
        result = result[:expected]

    elif len(result) < expected:
        result = np.pad(
            result,
            ((0, expected-len(result)), (0, 0))
        )

    return result

def envelopes(n, start=0., end=1.):
    x = np.linspace(0, 1, n)

    p = np.clip(
        (x-start)/(end-start), 0, 1
    )

    return (
        np.cos(p*np.pi/2)[:, None],
        np.sin(p*np.pi/2)[:, None]
    )

# Fraction of overlap where the sweep begins, terminal cutoff in Hz.
FILTER_OUT = {
    "HP_GENTLE": (.5, 900),
    "HP_CENTER": (.25, 1800),
    "HP_EARLY": (0., 3000),
}


def high_pass_out(audio, start, cutoff):
    """Morph between zero-phase filters without restarting at block boundaries."""
    x = np.linspace(0, 1, len(audio))
    pos = np.clip((x - start) / (1 - start), 0, 1) * 12
    result = audio.astype(np.float64) * np.maximum(1 - pos, 0)[:, None]
    for i, hz in enumerate(np.geomspace(30, cutoff, 12), 1):
        sos = butter(2, hz, fs=SR, btype="highpass", output="sos")
        weight = np.maximum(1 - np.abs(pos - i), 0)
        result += sosfiltfilt(sos, audio, axis=0) * weight[:, None]
    return result


def blend(a, b, technique, *, return_contributions=False):
    assert a.shape == b.shape

    ga, gb = envelopes(len(a))

    if technique == "HP_CENTER_OVERLAP":
        # Full overlap with short edge ramps to avoid clicks.
        technique = "HP_CENTER"
        edge = min(sample(.01), len(a) // 2)
        ga = np.ones_like(ga)
        ga[-edge:, 0] = np.linspace(1, 0, edge)
        gb = ga[::-1]

    if technique == "SMOOTH":
        left, right = a*ga, b*gb
        mixed = left + right

    elif technique == "BASS_SWAP" or technique in FILTER_OUT:
        if technique in FILTER_OUT:
            a = high_pass_out(a, *FILTER_OUT[technique])
        sos = butter(
            4, 180,
            fs=SR,
            btype="lowpass",
            output="sos"
        )

        ab = sosfiltfilt(sos, a, axis=0)
        bb = sosfiltfilt(sos, b, axis=0)

        ar = a-ab
        br = b-bb

        ba, bg = envelopes(
            len(a), .375, .625
        )

        left, right = ar*ga + ab*ba, br*gb + bb*bg
        mixed = (
            ar*ga + br*gb
            + ab*ba + bb*bg
        )

    elif technique == "CUT":
        ga, gb = envelopes(len(a), .49, .51)
        left, right = a*ga, b*gb
        mixed = left + right

    else:
        raise ValueError(technique)

    assert np.max(abs(mixed[0]-a[0])) < 1e-5
    assert np.max(abs(mixed[-1]-b[-1])) < 1e-5

    if return_contributions:
        return mixed.astype(np.float32), left, right
    return mixed.astype(np.float32)

