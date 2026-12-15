"""Run from the repository root with python -m audio_engine.benchmark_overlap."""
import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from .preview import render

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / 'research/audio'
OUTPUT = AUDIO / 'benchmarks/overlap_v1'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest = json.loads((ROOT / 'audio_engine/benchmarks/overlap_v1.json').read_text())
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for clip in manifest['clips']:
        dest = OUTPUT / clip['file']
        cue = dict(startA=clip['outgoingStart'], startB=clip['incomingStart'],
                   duration=round(clip['outgoingEnd'] - clip['outgoingStart'], 5),
                   ratio=clip['incomingTimeRatio'])
        if clip['status'] in ('LISTENER_APPROVED', 'LISTENER_REVIEWED'):
            if digest(dest) != clip['sha256']:
                raise ValueError(f'Rated WAV changed: {dest}')
        else:
            paths = []
            for deck in ('outgoing', 'incoming'):
                path = AUDIO / 'input' / clip[deck]
                if digest(path) != clip[deck+'AudioId']:
                    raise ValueError(f'Unexpected recording: {path}')
                paths.append(path)
            render(paths, cue, manifest['recipe']['technique'], dest)
            clip['sha256'] = digest(dest)
        audio, sr = sf.read(dest)
        peak = float(np.max(np.abs(audio)))
        if (sr != 44100 or audio.shape[1] != 2 or not .01 < peak < .961
                or abs(len(audio)/sr - cue['duration'] - 10) > .05):
            raise ValueError(f'Invalid audio: {dest}')
        print(dest.name, round(len(audio)/sr, 3), round(peak, 4), flush=True)
    (OUTPUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
