# Beat This! recovery environment

The recovered environment lives at `~/.mixlab/envs/beat-intelligence`, outside the MixLab Desktop project. It uses Python 3.12.6 and the exact pinned dependencies in `requirements.lock.txt`. The original `.venv-music-ai` environment was preserved.

Recreate from the MixLab repository root with existing authorized access to the package index:

```bash
python3.12 -m venv "$HOME/.mixlab/envs/beat-intelligence"
"$HOME/.mixlab/envs/beat-intelligence/bin/python" -m pip install -r research/audio/beat_recovery/requirements.lock.txt
shasum -a 256 "$HOME/.cache/torch/hub/checkpoints/beat_this-final0.ckpt"
```

The cached `final0` checkpoint must have SHA-256 `8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331`. No model weight download was needed during this recovery. Run `File2Beats(checkpoint_path="final0", device="cpu", dbn=False)` with `torch.set_num_threads(4)`. The model code records beats and downbeats without bar repair.

The exact source recording fingerprints, model output, dependency versions, timings, and uncertainty flags are saved in the JSON files beside this README. The four WAV clips under `where_you_are_previews/` retain original audio timing and add distinct beat and downbeat markers. The markers are for human validation and do not establish musical accuracy by themselves.

## V11.2A continuation

`where_you_are_human_validation_v11_2a.json` records the user's four sampled listening passes and binds them to the exact analysis and preview fingerprints. `beauty_and_a_beat_v11_2a.json` contains the next recording's raw Beat This! output. `structure_v11_2a.py` adapts the existing `audio_engine/phrase_intelligence.py` novelty method to these two grids; its boundaries remain unverified research signals. `placements_v11_2a.py` prepares timing comparisons without rendering. `timeline_v11_2a.html` shows both grids and research signals. Vocal activity is unknown for these exact recordings.

The local checkpoint selectively includes the lock, instructions, code, compact JSON evidence, manifests, and HTML timeline. Source MP3s, model weights, environments, and generated WAVs are excluded. Beauty and a Beat must pass human beat/downbeat listening validation before the prepared transition experiment is rendered.

## V11.2A.1 human gate and placement comparison

The user subsequently confirmed that beats and downbeats sounded correct in all four sampled Beauty and a Beat previews. `beauty_and_a_beat_human_validation_v11_2a1.json` records those four judgments with exact fingerprints. It does not validate the entire recording.

The renderer needs SciPy in addition to the original Beat This! lock. The local beat-intelligence environment received `scipy==1.16.3`; the additive pin is in `preview_requirements.lock.txt`. Reproduce with:

```bash
"$HOME/.mixlab/envs/beat-intelligence/bin/python" -m pip install -r research/audio/beat_recovery/preview_requirements.lock.txt
PYTHONPATH=. "$HOME/.mixlab/envs/beat-intelligence/bin/python" research/audio/beat_recovery/render_placement_comparison_v11_2a1.py
```

Rendering also used FFmpeg 9.0.1 and Rubber Band 4.0.0. The output under `placement_comparison_v11_2a1/` contains five WAVs, a public manifest, an evaluation template, and a separate concealed key. All five use `audio_engine.preview.render` with `HP_CENTER_OVERLAP`. FFmpeg two-pass linear loudness normalization targets -16 LUFS and a -1 dBTP ceiling. The rendered WAVs remain local and are excluded from Git.
