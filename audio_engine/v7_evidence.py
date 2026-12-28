"""V7 GPU evidence pipeline: discover the authorized library, cache model output.

python -m audio_engine.v7_evidence doctor
python -m audio_engine.v7_evidence run [--watch]
python -m audio_engine.v7_evidence status

Reads only MIXLAB_AUDIO_INPUT. Base spectral analysis comes from the existing
worker (MIXLAB_AUDIO_ANALYSIS); this adds Beat This! grids and Demucs stem
envelopes. Each stage has its own content- and weight-keyed cache, so changing
one model never recomputes the other. Nothing here downloads recordings.
"""
import argparse
import hashlib
import importlib
import json
import math
import os
import platform
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from audio_engine.library import analysis_root, files_in, input_root

SR = 44100
STEP = .1
STEMS = ("drums", "bass", "other", "vocals")
SCHEMA = "v7.1"
SHARED = ("numpy", "scipy", "soundfile", "ffmpeg", "library", "analysis", "state")
NEEDS = dict(cpu=(*SHARED, "rubberband"), gpu=(*SHARED, "torch", "beat_this", "demucs", "cuda"))


def state_root():
    return Path(os.environ.get("MIXLAB_V7_STATE", analysis_root().parent / "v7")).expanduser().resolve()


def write_json(path, value):
    """Atomic, and readable by the other containers sharing the volume."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False, encoding="utf-8") as f:
        temporary = Path(f.name)
        try:
            json.dump(value, f, allow_nan=False)
        except BaseException:
            f.close()
            temporary.unlink(missing_ok=True)
            raise
    temporary.chmod(0o644)
    temporary.replace(path)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def file_hash(path):
    h = hashlib.sha256()  # not file_digest: mixlab-ai may run Python older than 3.11
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def discover(root, state):
    """Unique recordings by content; hashes are reused while size and mtime hold."""
    cache = read_json(state / "library-index.json") or {}
    index, recordings = {}, {}
    for path in files_in(root):
        if path.name == "test_120bpm.wav":  # analyzer fixture, as in the worker
            continue
        relative = path.relative_to(root).as_posix()
        stat = path.stat()
        old = cache.get(relative)
        signature = [stat.st_size, stat.st_mtime_ns]
        aid = old["audioId"] if old and old["signature"] == signature else file_hash(path)
        index[relative] = {"audioId": aid, "signature": signature}
        recordings.setdefault(aid, path)
    if index != cache:
        write_json(state / "library-index.json", index)
    return recordings


def decode(path):
    raw = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                                   "-f", "f32le", "-ar", str(SR), "-ac", "2", "-"], timeout=300)
    audio = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    if len(audio) < SR or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 1e-7:
        raise ValueError("Invalid, silent or very short decoded audio")
    return audio


def weights_hash(models):
    """Bind caches to the loaded weights, wherever the checkpoint came from."""
    h = hashlib.sha256()
    for model in models:
        for name, tensor in sorted(model.state_dict().items()):
            h.update(name.encode())
            h.update(tensor.detach().cpu().contiguous().flatten().numpy().tobytes())
    return h.hexdigest()


class BeatTracker:
    """Beat This! (MIT code and weights), minimal post-processing, no madmom DBN."""
    name = "beat-this"

    def __init__(self, checkpoint="final0", device="cuda"):
        from beat_this.inference import Audio2Beats
        self.model = Audio2Beats(checkpoint_path=checkpoint, device=device, dbn=False)
        self.device = device
        self.revision = weights_hash([self.model.model])

    def __call__(self, audio, rate=SR):
        beats, downbeats = self.model(np.asarray(audio, dtype=np.float32), rate)
        return [float(t) for t in beats], [float(t) for t in downbeats]


class Separator:
    """Demucs. The code is MIT; upstream calls the weights' license unclear.

    shifts=0 keeps separation deterministic.
    """

    def __init__(self, model="htdemucs", device="cuda", loaded=None):
        if loaded is None:
            from demucs.pretrained import get_model
            loaded = get_model(model)
        self.model = loaded
        self.name = "demucs:" + model
        self.device = device
        if set(self.model.sources) != set(STEMS) or self.model.samplerate != SR or self.model.audio_channels != 2:
            raise ValueError("Expected a four-stem 44.1 kHz stereo Demucs model")
        self.revision = weights_hash(getattr(self.model, "models", [self.model]))

    def __call__(self, audio):
        import torch
        from demucs.apply import apply_model
        wave = torch.from_numpy(np.array(audio, dtype=np.float32).T)
        reference = wave.mean(0)
        mean, std = reference.mean(), reference.std().clamp_min(1e-8)
        batch = ((wave - mean) / std)[None]
        options = dict(device=self.device, shifts=0, split=True, overlap=.25, progress=False)
        with torch.inference_mode():
            try:
                out = apply_model(self.model, batch, **options)
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                out = apply_model(self.model, batch, segment=4, **options)
        out = (out[0] * std + mean).cpu().numpy()
        return {name: out[i].T for i, name in enumerate(self.model.sources)}


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.


def frame_rms(x, size):
    n = len(x) // size
    return np.sqrt(np.mean(np.square(x[:n*size], dtype=np.float64).reshape(n, -1), axis=1))


def reconstruction(audio, stems):
    """Sum-of-stems check. It bounds arithmetic error, not separation quality."""
    lengths = [len(audio), *(len(s) for s in stems.values())]
    n = min(lengths)
    total = sum(s[:n] for s in stems.values())
    snr = 20*math.log10(max(rms(audio[:n]), 1e-12)/max(rms(audio[:n]-total), 1e-12))
    correlation = float(np.corrcoef(audio[:n:10].ravel(), total[::10].ravel())[0, 1])
    delta = (max(lengths)-n)/SR*1000
    if not math.isfinite(correlation):
        correlation = 0.
    correlation = float(np.clip(correlation, -1, 1))
    return dict(snrDb=snr, correlation=correlation, lengthDifferenceMs=delta,
                passed=bool(snr >= 20 and correlation >= .99 and delta <= 10))


def stem_envelopes(audio, stems):
    size = round(STEP*SR)
    original = np.maximum(frame_rms(audio, size), 1e-8)
    row = {**reconstruction(audio, stems), "step": STEP}
    for name in STEMS:
        level = frame_rms(stems[name][:len(audio)], size)
        n = min(len(level), len(original))
        row[{"vocals": "vocal"}.get(name, name)+"Relative"] = np.round(level[:n]/original[:n], 5).tolist()
    return row


def cached(path, revision):
    row = read_json(path)
    return row if row and row.get("schema") == SCHEMA and row.get("revision") == revision else None


def process(recordings, analysis, state, tracker, separator, log=print):
    """Run only missing stages. One bad file never stops the library."""
    report = dict(discovered=len(recordings), awaitingBaseAnalysis=[], beats=dict(cached=0, computed=0),
                  stems=dict(cached=0, computed=0, gateFailed=0), failed=[])
    for aid, path in recordings.items():
        # The V6 profiles need base features; the existing worker produces them.
        if not (analysis / (aid+".json")).is_file():
            report["awaitingBaseAnalysis"].append(path.name)
        audio = None
        try:
            for stage, model in (("beats", tracker), ("stems", separator)):
                if model is None:
                    continue
                target = state / stage / (aid+".json")
                row = cached(target, model.revision)
                if row:
                    report[stage]["cached"] += 1
                else:
                    if audio is None:
                        audio = decode(path)
                    started = time.perf_counter()
                    row = dict(schema=SCHEMA, audioId=aid, revision=model.revision, model=model.name,
                               device=str(model.device), duration=len(audio)/SR, provenance="model_prediction")
                    if stage == "beats":
                        row["beats"], row["downbeats"] = model(audio)
                    else:
                        row.update(stem_envelopes(audio, model(audio)))
                    row["seconds"] = round(time.perf_counter()-started, 3)
                    if file_hash(path) != aid:
                        raise ValueError("Recording changed during analysis")
                    write_json(target, row)
                    report[stage]["computed"] += 1
                    log(f"{stage.upper()} {row['seconds']:.1f}s {path.name}", flush=True)
                if stage == "stems" and not row["passed"]:
                    report[stage]["gateFailed"] += 1
        except Exception as exc:
            report["failed"].append(dict(file=path.name, error=f"{type(exc).__name__}: {exc}"))
            log("FAILED", path.name, type(exc).__name__, exc, flush=True)
    write_json(state / "last-run.json", report)
    return report


def load_evidence(aid, analysis=None, state=None):
    """Return (base, grid, stems) or raise ValueError naming what is missing."""
    analysis, state = analysis or analysis_root(), state or state_root()
    rows = [read_json(p) for p in (analysis/(aid+".json"), state/"beats"/(aid+".json"), state/"stems"/(aid+".json"))]
    for name, row in zip(("base analysis", "beat grid", "stem evidence"), rows):
        if row is None:
            raise ValueError("Missing "+name)
        if row["audioId"] != aid:
            raise ValueError("Recording mismatch in "+name)
    return rows


def doctor():
    """Report what this container can do; change nothing."""
    checks = {"python": platform.python_version()}
    for module in ("numpy", "scipy", "soundfile", "torch", "beat_this", "demucs"):
        try:
            loaded = importlib.import_module(module)
            checks[module] = getattr(loaded, "__version__", "installed")
        except Exception as exc:
            checks[module] = f"MISSING ({type(exc).__name__})"
    for tool in ("ffmpeg", "rubberband"):
        checks[tool] = shutil.which(tool) or "MISSING"
    try:
        import torch
        checks["cuda"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "MISSING"
    except Exception:
        checks["cuda"] = "MISSING"
    library, analysis, state = input_root(), analysis_root(), state_root()
    checks["library"] = f"{library} ({sum(1 for _ in files_in(library))} audio files)" if library.is_dir() else f"MISSING ({library})"
    checks["analysis"] = f"{analysis} ({len(list(analysis.glob('*.json')))} analyses)" if analysis.is_dir() else f"MISSING ({analysis})"
    parent = next(p for p in (state, *state.parents) if p.exists())
    checks["state"] = f"{state} ({'writable' if os.access(parent, os.W_OK) else 'MISSING write access'})"
    return checks


def status():
    recordings = discover(input_root(), state_root())
    rows = []
    for aid, path in recordings.items():
        try:
            load_evidence(aid)
            rows.append(dict(file=path.name, audioId=aid, status="ready"))
        except ValueError as exc:
            rows.append(dict(file=path.name, audioId=aid, status=str(exc)))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor").add_argument("--need", choices=sorted(NEEDS), help="Fail if this role lacks something")
    sub.add_parser("status")
    run = sub.add_parser("run")
    run.add_argument("--device", default="cuda", help="cuda, or an explicit cpu; never falls back silently")
    run.add_argument("--beat-checkpoint", default="final0")
    run.add_argument("--demucs-model", default="htdemucs")
    run.add_argument("--watch", action="store_true")
    run.add_argument("--interval", type=int, default=60)
    args = p.parse_args()
    if args.command == "status":
        print(json.dumps(status(), indent=2))
        return 0
    if args.command == "doctor":
        checks = doctor()
        print(json.dumps(checks, indent=2))
        missing = [name for name in NEEDS.get(args.need, ()) if "MISSING" in str(checks[name])]
        if args.need:
            print("NOT READY, missing: "+", ".join(missing) if missing else "READY for "+args.need+" steps", flush=True)
        return int(bool(missing))
    if not input_root().is_dir():
        p.error("Configured library does not exist: "+str(input_root()))
    if args.interval < 5:
        p.error("--interval must be at least 5 seconds")
    if args.device.startswith("cuda"):
        import torch
        if not torch.cuda.is_available():
            p.error("CUDA is unavailable here; pass --device cpu to accept a slow run")
    tracker = BeatTracker(args.beat_checkpoint, args.device)
    separator = Separator(args.demucs_model, args.device)
    while True:
        report = process(discover(input_root(), state_root()), analysis_root(), state_root(), tracker, separator)
        print(json.dumps(report, indent=2), flush=True)
        if not args.watch:
            return int(bool(report["failed"]))
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
