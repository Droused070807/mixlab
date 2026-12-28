# Phase 1F upstream evaluation shortlist

Repository descriptions, source READMEs and repository license metadata checked
2026-12-27. No third-party code, models, or audio imported during Phase 1E.
The license of each pinned revision, dependencies, checkpoints and training
metadata must be checked independently before reuse or distribution.

| Repository | Repository license | What to evaluate |
|---|---|---|
| [VertexSelection/automix-engine](https://github.com/VertexSelection/automix-engine) | LGPL-2.1 | Closest end-to-end reference: CUE-DETR, stem-based beat alignment, vocal-aware handoff, return to target tempo, cached intermediates, rendered-grid validation. README describes two input files. Review algorithms and license obligations; don't copy wholesale. |
| [ETH-DISCO/cue-detr](https://github.com/ETH-DISCO/cue-detr) | MIT | Predicted DJ cue candidates; research README describes MP3 inference and Python 3.11.9. Existing MixLab cue_research.py already calls the pinned model. |
| [CPJKU/beat_this](https://github.com/CPJKU/beat_this) | MIT | Beats and downbeats from a local file; CLI/Python batch inference. Already pinned in MixLab music_ai_requirements.lock.txt. |
| [mir-aidj/all-in-one](https://github.com/mir-aidj/all-in-one) | MIT | Tempo, downbeats, phrase/section boundaries and labels. Existing MixLab structure environment uses all-in-one-mlx. Linux deployment requires separate dependency evaluation; do not install the Apple MLX stack into the default Linux image. |
| [facebookresearch/demucs](https://github.com/facebookresearch/demucs) | MIT | Drums/bass/vocals/other stem separation; repository archived, README points to [adefossez/demucs](https://github.com/adefossez/demucs). Existing research uses Demucs and Demucs-MLX. |
| [MZehren/Automix](https://github.com/MZehren/Automix) | MIT | Cue-in and automatic mix research; setup references Python 2 and an older Madmom fork, so treat as algorithm reference, not dependency. |
| [coleifer/huey](https://github.com/coleifer/huey) | MIT | Mature Python queue with SQLite storage, retries and scheduling. Evaluate if queue operations grow more complex; Phase 1E uses a small explicitly fenced SQLite queue, not Huey. |

Next: audit the existing research implementations and frozen benchmarks first.
Use the current baseline as comparator; isolate the model dependencies,
record model and checkpoint provenance, cache artifacts by recording/window,
and compare cue accuracy, beat/downbeat timing, vocal overlap, timing drift
after rendering, failure rates, compute time, and blind listening scores.
No promotion without adequate authorized recordings and validation; no
download of music from streaming sites. Public repository license metadata
does not establish rights to associated recordings or model checkpoints.
