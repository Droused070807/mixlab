"""Run a separate local worker; never downloads audio or executes user commands."""
import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
import wave

from fastapi import HTTPException
from audio_engine.library import files_in, SUPPORTED
from backend import audio_api, advanced_audio
from backend.jobs import JobStore, QueueFull, digest

logger = logging.getLogger("mixlab.worker")
ROOT = audio_api.ROOT
ANALYSIS_REVISION = digest((ROOT / "audio_engine/analyze.py").read_text())
RENDER_REVISION = digest([(ROOT / "audio_engine" / name).read_text() for name in ("preview.py", "preview_dsp.py")])


def audio_python():
    return Path(os.getenv("MIXLAB_AUDIO_PYTHON", ROOT / ".venv-audio/bin/python"))


def file_payload(path):
    stat = path.stat()
    return {"relative": path.relative_to(audio_api.INPUT).as_posix(), "size": stat.st_size,
            "mtime": stat.st_mtime_ns, "revision": ANALYSIS_REVISION}


def discover(store, *, retry_failed=False):
    """Only queue revisions in the configured authorized root; no media retrieval."""
    if not audio_api.INPUT.is_dir():
        return 0
    queued = 0
    for path in files_in(audio_api.INPUT):
        if path.name == "test_120bpm.wav":
            continue
        try:
            payload = file_payload(path)
            old = store.get(digest(["analysis", payload]))
            revive = bool(old and old["status"] == "failed" and retry_failed)
            if old and old["status"] == "succeeded":
                try:
                    audio_api.resolve_audio(audio_api.load_analysis(old["result"]["audioId"]))
                except (HTTPException, KeyError, OSError, TypeError):
                    revive = True
            if old and not revive:
                continue
            store.enqueue("analysis", payload, revive=revive)
            queued += 1
        except QueueFull:
            break
        except OSError:
            continue
    if queued:
        logger.info("library_scan queued=%s", queued)
    return queued


def validated_file(payload):
    relative = Path(payload["relative"])
    path = (audio_api.INPUT / relative).resolve()
    if (relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(audio_api.INPUT)
            or path.suffix.lower() not in SUPPORTED or not path.is_file()):
        raise HTTPException(409, "Local recording is no longer available.")
    if file_payload(path) != payload:
        raise HTTPException(409, "Local recording changed; the next scan will queue its new revision.")
    return path


def run_command(args, timeout):
    # Do not return subprocess stderr or filesystem paths to clients.
    done = subprocess.run([str(audio_python()), *map(str,args)], cwd=ROOT,
                          capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        logger.warning("audio_subprocess_failed code=%s stderr=%s", done.returncode, done.stderr[-1500:])
        raise subprocess.CalledProcessError(done.returncode, args)
    return done.stdout


def current_cue(payload):
    if payload["revision"] != RENDER_REVISION:
        raise HTTPException(409, "Renderer changed. Submit the transition again.")
    if payload.get("mode")=="experimental":
        paths,cue=advanced_audio.prepare(payload["a"],payload["b"])
    else:
        paths,cue=audio_api.prepare_pair(payload["a"],payload["b"])
    if cue["planId"] != payload["planId"]:
        raise HTTPException(409, "Transition plan changed. Validate again before rendering.")
    return paths, cue


def execute(store, job):
    payload = job["payload"]
    if job["kind"] == "analysis":
        validated_file(payload)
        stdout = run_command(["-m", "audio_engine.analyze", "--file", payload["relative"]], 300)
        audio_id = json.loads(stdout.strip().splitlines()[-1])["audioId"]
        validated_file(payload)
        audio_api.resolve_audio(audio_api.load_analysis(audio_id))
        return {"audioId":audio_id}
    if job["kind"] != "render" or payload["technique"] not in audio_api.TECHNIQUES:
        raise HTTPException(422, "Unsupported job.")
    paths, cue = current_cue(payload)
    # Unique claim-specific artifact; stale workers cannot overwrite a newer attempt.
    artifact = store.root / (job["id"] + "-" + job["claim"] + ".wav")
    try:
        run_command(["-m", "audio_engine.preview", *paths, json.dumps(cue), payload["technique"], artifact], 90)
        current_cue(payload)
        with wave.open(str(artifact)) as wav:
            if wav.getnframes() <= 0 or wav.getnchannels() != 2 or wav.getframerate() != 44100:
                raise ValueError("Invalid rendered WAV")
        return {"artifact": artifact.name, "bytes":artifact.stat().st_size, "planId":cue["planId"]}
    except BaseException:
        artifact.unlink(missing_ok=True)
        raise


def run_one(store):
    job = store.claim()
    if not job:
        return False
    logger.info("job_started id=%s kind=%s attempt=%s", job["id"], job["kind"], job["attempts"])
    try:
        result = execute(store, job)
        if not store.finish(job, result=result) and result.get("artifact"):
            (store.root / result["artifact"]).unlink(missing_ok=True)
    except HTTPException as exc:
        store.finish(job, error=str(exc.detail), retryable=exc.status_code >= 500)
    except (OSError, subprocess.SubprocessError):
        logger.exception("job_execution_failed id=%s", job["id"])
        store.finish(job, error="Audio process failed; check local worker logs.", retryable=True)
    except Exception:
        logger.exception("job_invalid id=%s", job["id"])
        store.finish(job, error="Invalid analysis or render output.", retryable=False)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Discover files and process at most one available job.")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if args.interval < 5:
        parser.error("Interval must be at least five seconds.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    store = JobStore()
    worker = uuid.uuid4().hex
    stop = threading.Event()

    def beat():
        while not stop.is_set():
            try:
                store.heartbeat(worker)
            except Exception:
                logger.exception("worker_heartbeat_failed")
            stop.wait(5)

    if not args.once:
        threading.Thread(target=beat, daemon=True).start()
    next_scan = 0
    try:
        while True:
            if time.monotonic() >= next_scan:
                discover(store)
                store.prune()
                next_scan = time.monotonic() + args.interval
            worked = run_one(store)
            if args.once:
                break
            if not worked:
                stop.wait(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


if __name__ == "__main__":
    main()
