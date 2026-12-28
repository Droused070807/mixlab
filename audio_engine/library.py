"""Shared, explicitly configured local audio root (never a remote downloader)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPPORTED = {".mp3", ".wav", ".flac", ".m4a"}


def input_root():
    return Path(os.environ.get("MIXLAB_AUDIO_INPUT", ROOT / "research/audio/input")).expanduser().resolve()


def analysis_root():
    return Path(os.environ.get("MIXLAB_AUDIO_ANALYSIS", ROOT / "research/audio/analysis")).expanduser().resolve()


def files_in(root):
    root = root.resolve()
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() in SUPPORTED and path.is_file() and not path.is_symlink():
            if path.resolve().is_relative_to(root):
                yield path


def normalize_isrc(value):
    import re
    if not isinstance(value, str):
        return ""
    value = value.strip().replace("-", "").upper()
    return value if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", value) else ""
