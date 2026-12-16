"""Generate listening-only beat markers for the exact V11.2A recording."""
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[3]
BASE = Path(__file__).resolve().parent
analysis = json.loads((BASE / "beauty_and_a_beat_v11_2a.json").read_text())
source = ROOT / analysis["recording"]
out = BASE / "beauty_and_a_beat_previews"
out.mkdir(exist_ok=True)
beats = np.asarray(analysis["beats"])
downbeats = np.asarray(analysis["downbeats"])
duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(source)]))
starts = [0.0, 32.0, round(duration * .48, 1), round(duration * .80, 1)]
labels = ["01-intro", "02-first-section", "03-middle", "04-later-section"]
rows = []
sr = 44100
for label, start in zip(labels, starts):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-ss", str(start), "-i", str(source), "-t", "15", "-f", "f32le", "-ac", "2", "-ar", str(sr), "-"])
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    original_rms = float(np.sqrt(np.mean(x ** 2)))
    be = [float(t) for t in beats if start <= t < start + len(x) / sr]
    db = [float(t) for t in downbeats if start <= t < start + len(x) / sr]
    for times, hz, amplitude, length, decay in [(be, 880, .10, .045, 65), (db, 1320, .18, .115, 32)]:
        for t in times:
            i = round((t - start) * sr)
            n = min(round(length * sr), len(x) - i)
            if n > 0:
                tt = np.arange(n) / sr
                x[i:i+n] += (amplitude * np.sin(2*np.pi*hz*tt) * np.exp(-tt*decay))[:, None]
    gain = min(1.0, .95 / max(float(np.max(abs(x))), 1e-9))
    x *= gain
    path = out / (label + ".wav")
    sf.write(path, x, sr, subtype="PCM_16")
    rows.append(dict(label=label, startSeconds=start, durationSeconds=len(x)/sr, beatMarkers=len(be), downbeatMarkers=len(db), originalRms=original_rms, gainApplied=gain, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
(out / "manifest.json").write_text(json.dumps(dict(recordingSha256=analysis["recordingSha256"], analysisSha256=hashlib.sha256((BASE / "beauty_and_a_beat_v11_2a.json").read_bytes()).hexdigest(), checkpointSha256=analysis["checkpointSha256"], markerDesign="880 Hz beat tick; 1320 Hz louder downbeat chime; original timing", previews=rows), indent=2) + "\n")
html = ['<!doctype html><meta charset="utf-8"><title>MixLab beat check</title><style>body{background:#111;color:#eee;font:16px system-ui;max-width:700px;margin:40px auto}audio{width:100%}</style><h1>Beauty and a Beat · beat and downbeat check</h1><p>Short tick: beat. Higher, louder chime: downbeat. Original timing is preserved.</p>']
for row in rows:
    html.append(f'<h2>{row["label"]} · {row["startSeconds"]:.1f}s</h2><audio controls src="{row["label"]}.wav"></audio>')
(out / "index.html").write_text("\n".join(html))
print([(r["label"], r["startSeconds"], r["beatMarkers"], r["downbeatMarkers"]) for r in rows])
