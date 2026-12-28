"""Fail fast before serving or running the audio suite."""
import argparse
from importlib import import_module
import shutil
import sys


def check(role):
    checks = {
        "backend": ("duckdb", "fastapi", "uvicorn"),
        "audio": ("numpy", "scipy", "soundfile", "librosa", "mutagen"),
    }
    issues = []
    if sys.version_info[:2] != (3, 12):
        issues.append("Python 3.12 is required")
    for module in checks[role]:
        try:
            import_module(module)
        except Exception as exc:
            issues.append(f"{module}: {type(exc).__name__}: {exc}")
    if role == "audio":
        for executable in ("ffmpeg", "rubberband"):
            if not shutil.which(executable):
                issues.append(f"{executable} executable missing from PATH")
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("backend", "audio"))
    issues = check(parser.parse_args().role)
    if issues:
        print("\n".join(issues), file=sys.stderr)
        sys.exit(1)
    print("Environment ready")
