# MixLab 🎧

A Spotify transition-planning website built with **React 19, Vite and Tailwind CSS**.

## Run locally

```bash
git clone https://github.com/Droused070807/mixlab.git
cd mixlab
npm install
npm run dev
```

Open **http://127.0.0.1:8000/**.

## Spotify setup

1. Create a developer app at https://developer.spotify.com/dashboard.
2. Add redirect URI **http://127.0.0.1:8000/** exactly.
3. Paste your public **Client ID** into MixLab and connect (no client secret).
4. Paste a playlist URL to import tracks.

### Current functionality

Spotify PKCE sign-in and paginated playlist import (subject to Spotify app access), manual/bulk tracks, rough BPM detection for locally selected audio, Spotify transition preset picker, illustrated waveform curves, heuristic transitions, smart reorder, local storage and JSON export.

**Limitations:** imported Spotify BPM and keys are unknown. Waveforms are illustrative, local BPM is a rough estimate, and Studio does not play or sync Spotify transitions. Audio Lab uses separate local recordings.

## Updating

Run `git pull` and `npm run dev` after new commits.

## Local transition previews

Audio Lab runs in Vite development mode. Use Python 3.12, FFmpeg and the Rubber Band CLI on your PATH. For a fresh checkout, install dependencies from the project root.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock.txt
python3.12 -m venv .venv-audio
.venv-audio/bin/python -m pip install -r audio_engine/requirements.lock.txt
mkdir -p research/audio/input
```

Check your environments before serving:

```sh
.venv/bin/python scripts/check_environment.py backend
.venv-audio/bin/python scripts/check_environment.py audio
```

The audio check requires the standalone Rubber Band CLI (for example, `rubberband-cli` on Debian/Ubuntu), not just the FFmpeg rubberband filter. The catalog is read-only; provision both `research/data/mixlab.duckdb` and `research/data/mixlab_v87.duckdb` separately. Missing or incompatible catalog data returns HTTP 503 rather than fabricated metadata.

Run deterministic checks without real recordings or catalog files:

```sh
npm test
npm run build
.venv/bin/python -m unittest discover -s tests -v
.venv-audio/bin/python -m unittest audio_engine.test_compatibility audio_engine.test_taste audio_engine.test_preview -v
```

Place two or more local MP3, WAV, FLAC or M4A files in `research/audio/input`. Run analysis again whenever you add recordings. Studio's file picker does not populate this library.

```sh
.venv-audio/bin/python -m audio_engine.analyze
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8877
```

Run `npm run dev` in another terminal. Open Audio Lab and select a different recording on each deck. Choose Smooth blend, Bass swap or Quick cut to render a preview. Press play or Save WAV. Changing either track clears the in-memory previews. Manual decks play independently.

The API launches `.venv-audio/bin/python` for rendering. Set `MIXLAB_AUDIO_PYTHON` to override this interpreter. Run the audio tests with `.venv-audio/bin/python -m unittest audio_engine.test_preview`.

### Automatically index your own music library

Spotify playlist imports retain recording IDs, ISRC, all artist credits and duration.
ISRC provides a shared recording identifier when available, with separate source
IDs and content hashes. MixLab can recommend metadata-only tracks without a local audio file; actual audio
analysis and WAV rendering require authorized local recordings. Spotify links are
not audio files, and MixLab does not download audio from streaming sites.

Set the same folder for the analyzer and backend (the default is
`research/audio/input`). The indexer recursively discovers MP3, WAV, FLAC and
M4A files in that folder and stores content-hash keyed analyses. It does not
follow external symlinks or modify your music files.

```sh
export MIXLAB_AUDIO_INPUT="/path/to/your/authorized/music"
.venv-audio/bin/python -m audio_engine.analyze --watch
```

Start the backend with the same environment variable in another terminal.
The optional watcher checks for new or changed files every 30 seconds while
running; Ctrl+C stops it. Omit `--watch` for a one-time scan. Refresh the
library in Audio Lab or use **Refresh metadata & local audio** in Studio.
A matching ISRC, complete credits, version title and duration can link a unique
analyzed file. Title/artist/duration-only matches remain suggestions requiring
review, and ambiguous recordings are never automatically selected. ISRC links
identify recordings, not identical masters.

### Unified recommendation contract (v1.0)

`POST /api/recommendations` accepts three scopes:

| Scope | Required inputs | Ranking policy |
| --- | --- | --- |
| `catalog` | Catalog/Spotify `id`, optional `seed`, options | Existing DuckDB catalog and personalized rankers |
| `playlist` | `seed`, `tracks`, `tolerance` | Shared metadata compatibility |
| `audio` | Exact local `audioId`, `mode`, `votes` | Existing Classic, Hybrid, Two-stage or experimental Personalized |

The response includes `contractVersion`, `scope`, `source`, and ordered
`recommendations`. Each row carries an `assessment` with requested/actual
engine, score basis, compatibility score, ranking score, discovery score
when available, component scores, missing components, eligibility, fallback,
preference scope and a separate transition assessment. A metadata fit is
not an audio similarity score; these scores are not calibrated against one
another, and ranking points may include preference adjustments. The original
ranking order is retained rather than averaging scores from different engines.

Transition status is explicit: `metadata_only`, `review_required`,
`not_evaluated`, `plan_available`, `incompatible`, or `unavailable`.
A cue plan does not prove rendering or listening quality. No recommendation
response claims a rendered transition. Legacy API routes remain available.
Discover and Audio Lab use the unified API; playlist scoring also works offline
via a fixture-tested browser implementation. My Music retains directional
feedback; Audio Lab retains symmetric recording-pair votes. Classic remains
the default audio ranker.

### Cue selection

Listener-approved entries in `research/audio/beat_research/transition_intelligence.json` apply only to the exact recording IDs in the tested order. The listener pick refers to prior research, not a rating of the new WAV. Other pairs use a 16-beat overlap near the end of A and the first detected beat of B. This estimate assumes a steady grid and does not verify phrase boundaries, key or vocal overlap. The fallback rejects drift over 120 ms or duration adjustments over 8%. Deck B stays time-stretched through the end of the clip.

### Picking a local recording

Audio Lab ranks playable Deck B candidates for the selected Deck A before rendering. Classic is the default. The optional two-stage mode shortlists playable tracks by 60% CLAP and 40% EffNet. It keeps the top half (minimum 6 when available, maximum 16), plus playable likes and approved cues. Poor pairs are excluded. It then scores the shortlist using rhythm (45%), tone (25%), texture (15%), level (10%) and tempo (5%) before applying feedback. The selectable single-pass hybrid mode uses CLAP (40%), Discogs-EffNet (25%), rhythm (15%), whole-track chroma (10%), level (5%) and tempo (5%). Classic MixLab is selectable and is the fallback for a missing or invalid index entry. Classic compares the cue regions for onset patterns (30%), spectral balance (20%), RMS level (15%) and tempo adjustment (10%), plus whole-track chroma (25%). The score is a heuristic. A score below 60 stays off the shortlist unless the pair is liked or has an approved transition. Eligible likes come first, followed by previously approved transitions and then other suggestions.

Good pair and Poor pair are symmetric recording preferences stored in this browser at this origin. Poor pairs stay available manually. Clear preference overrides a benchmark exclusion locally. Votes also adjust similar candidates for the same starting track by up to six points. Preview ratings do not count as song-pair votes. Run tests with `.venv-audio/bin/python -m unittest audio_engine.test_compatibility audio_engine.test_preview`.

### Local neural indexes

The [source manifest](audio_engine/library_sources.json) lists the 189 added recordings, their licenses, artist credits, download links and SHA-256 hashes. The local input files, analyses, weights, embeddings and listening clips under research/audio are excluded from Git. The index is keyed by the recording hash. The web API reads cached vectors without importing PyTorch or TensorFlow.

For new recordings, run the analysis step above, then run the following from the repository root with Python 3.12 and FFmpeg. For a fresh environment install the audio requirements and the three ML packages listed below. Place the CLAP checkpoint directory and Discogs-EffNet graph from the [model instructions](audio_engine/benchmarks/pretrained.md) in research/audio/models or set MIXLAB_MODELS. Both are already present in this local workspace.

```sh
.venv-audio/bin/python -m pip install tensorflow==2.22.0 torch==2.15.0 transformers==4.57.6
.venv-audio/bin/python -m audio_engine.embeddings
```

Refresh Audio Lab after indexing. The runner skips existing entries. To rebuild a corrupt entry move its JSON file out of research/audio/embeddings_v1 and repeat the command.

### Blind round 2

Three starting tracks each get a candidate from Classic, CLAP, EffNet and hybrid. Selection is restricted to the new catalog and a maximum 5% stretch. Shared choices play once. All clips use smooth fades, four bars and five seconds of context per side. This round uses saved benchmark preferences only. Browser votes stay in the browser.

The local round already exists. To serve it again run `python3 -m http.server 8013 --bind 127.0.0.1 --directory research/audio/benchmarks/blind_02/listen` and open http://127.0.0.1:8013/. Keep the key outside the served directory. On a new installation with the original recordings and indexes, `python -m audio_engine.blind_hybrid` generates a fresh randomized order. Preserve the existing key when interpreting saved ratings.

### Blind round 3

The [round 2 analysis](audio_engine/benchmarks/round_02_analysis.md) motivated an experimental two-stage comparison. Four starting tracks each get one pick per ranker (Classic, Hybrid, Two-stage). The common candidate pool excludes rated pairs in either order and limits stretch to 5%. Previously liked and disliked pairs provide feedback examples outside the pool. This round tests fresh pairs within the same library, not generalization to unfamiliar artists.

Run `python3 -m http.server 8014 --bind 127.0.0.1 --directory research/audio/benchmarks/blind_03/listen` to restart the player. The key must stay outside the served folder. To generate a new copy only in a workspace without an existing key, use `python -m audio_engine.blind_hybrid 3`. The order is randomized and cannot be used with ratings from another copy.

### Personalized ranking and blind round 4

Personalized is an experiment alongside Classic. Run `python -m audio_engine.taste` after adding numeric song-fit feedback to the song_fit_*.json files. The runner reconstructs features from the saved cues and local vectors. Each unordered recording pair contributes its latest reviewed rating in file order. The model uses ridge regression (penalty 20) on the five Classic features plus CLAP and EffNet similarity. The serving score averages Classic and predicted song fit scaled to 100, then applies the existing taste adjustment. Browser votes affect the live shortlist separately. Transition execution scores never train the song-fit model.

A candidate needs playable timing, a Classic score of at least 60, a final score of at least 60, and an estimated fit of at least 3/5. Explicit likes and prior approvals can clear score thresholds, while poor-pair votes still exclude the match. Missing model data falls back to Classic. If no eligible track remains, an engine can pass.

[Validation](audio_engine/benchmarks/taste_validation.json) compares differently rated candidates with the same outgoing track. Each comparison removes all training rows involving any of its three recordings. Scores use frozen cue features without explicit votes, automatic approval, or final selection gates. In the first 31 ratings, Classic won 32 of 52 comparisons with two ties, and Personalized won 31 with two ties. Five starting tracks contribute comparisons and 29 comparisons share one starting track, so the outcomes are correlated. The [fitted model](audio_engine/benchmarks/taste_v1.json) is experimental.

Round 4 used six fixed starting tracks and the 141 new incoming recordings marked expansion. Each engine could pick one previously unrated pair per starting song within the 5% stretch limit or pass. Count shared picks once per engine and report passes separately. The private key is outside the listening directory. Restart the existing player with:

```sh
python3 -m http.server 8015 --bind 127.0.0.1 --directory research/audio/benchmarks/blind_04/listen
```

The original clip order must be preserved for interpreting ratings. Only on a new workspace without that key, `python -m audio_engine.blind_hybrid 4` creates a randomized round. Run the test suite with `python -m unittest audio_engine.test_compatibility audio_engine.test_taste audio_engine.test_preview`.

### Studio transition queue (Phase 1D)

Studio gives each playlist occurrence its own ID, including repeated recordings.
Manual Spotify settings survive reorders for unchanged adjacent directional
pairs; recommendations fill missing settings instead of overwriting them.
Select **Validate pair** or **Validate all** after the authorized local library
has been indexed. `POST /api/audio/transitions/plan` accepts up to 50 pairs
(`pairId`, `outgoing`, `incoming` recording identity objects) and returns
version 1.0 results with `plan_available`, `metadata_only`, `review_required`,
`incompatible` or `unavailable` status. Validation does not render or download
audio. Missing or ambiguous recordings remain unrenderable.

Open a validated pair in Audio Lab to load those exact recordings and display
cue markers. The cue plan ID binds the direction, timing, analysis revisions
and local file stats; the preview endpoint accepts it as an optional
`planId` query parameter and rejects a changed plan with HTTP 409. Revalidate
in Studio if analysis changes. Studio settings and local render recipes are
separate: arbitrary Spotify loops, effects, cue edits and curves are not
translated into DSP. Automatic cue timing is an estimate, not verified
phrase/downbeat detection, stem separation, or a listening-quality guarantee.

### Persistent local audio jobs (Phase 1E)

Start the backend and a separate worker using the same environment variables,
including `MIXLAB_AUDIO_INPUT`, `MIXLAB_AUDIO_ANALYSIS` (optional shared analysis
directory), `MIXLAB_JOB_DIR` (defaults to `.mixlab-jobs`) and
`MIXLAB_AUDIO_PYTHON`. Do not run the old watcher alongside the new worker.

```sh
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8877
# separate terminal, same environment:
.venv/bin/python -m backend.job_worker
```

The worker scans the authorized directory every 30 seconds, queues new file
revisions, and prioritizes interactive renders. Audio Lab displays the worker
and queue counts; refresh the library after analysis completes. The worker
persists jobs in SQLite, deduplicates submissions across restarts, bounds the
pending queue to 2,000 jobs, recovers expired claims, and retries transient
process errors at most twice (5s and 10s delays). Failed analysis jobs are not
automatically repeated indefinitely; after fixing the source or environment,
use `POST /api/audio/jobs/scan?retryFailed=true` to retry failed analyses.
Render cache entries expire after seven days; analysis ledger entries persist.
Logs go to the worker's stderr and include job IDs/status/attempt counts.
Only one worker is recommended for resource control; this is a single-machine
local queue, not a distributed processing service.

| Endpoint | Purpose |
| --- | --- |
| GET /api/audio/jobs/health | Worker heartbeat and status counts, independent of DuckDB |
| POST /api/audio/jobs/scan | Discover file revisions without rendering or downloading |
| POST /api/audio/jobs/render | Submit/reuse a job with a, b, technique and planId; retry=true resets a failed job |
| GET /api/audio/jobs/{job_id} | Poll queued/running/succeeded/failed |
| GET /api/audio/jobs/{job_id}/wav | Retrieve a completed preview only while its plan remains current |

The old synchronous preview endpoint is still supported. The background UI
polls status and can reconnect to the same job by selecting the same style;
leaving the page does not cancel persisted work. If the worker is unavailable,
a direct render of the suggested technique remains available. Cached results
are local private files; a job ID is not an authentication credential.

#### Containerized local backend and worker

Requires Docker Compose and a directory containing authorized audio files
(readable by UID 10001 inside the container). Optionally provide a separate
catalog folder. The image installs the two pinned Python environments plus
FFmpeg and Rubber Band; the source library is mounted read-only and shared
state uses a named volume. The API port is published on loopback only.

```sh
export MIXLAB_MUSIC_DIR="/path/to/your/authorized/music"
export MIXLAB_CATALOG_DIR="/path/to/your/catalog"  # optional
docker compose up --build
npm ci
npm run dev
```

The frontend still uses the existing local Vite proxy. This is not a public
multi-user deployment: authentication, tenant isolation, remote storage,
quota enforcement by bytes, and distributed workers are not implemented.
Container CI builds the image and exercises generated test pulses through
the real analyzer, durable queue, WAV renderer and cache retrieval. Cue
research generated on another machine is not baked into the image; the
checked-in overlap benchmark metadata remains available.

See [upstream evaluation shortlist](docs/upstream-evaluation.md) for the
next phase's candidate model integrations and license checks.

### Phase 1F — opt-in experimental audio intelligence

The default recommender, legacy cues, listener approvals and production stereo
recipes are unchanged. The challenger is disabled unless
`MIXLAB_ADVANCED_ENABLED=1` is set for **both** the API and preview worker.
It reads exact-recording, analysis-hash-bound artifacts from
`MIXLAB_ADVANCED_ANALYSIS` (default: sibling `advanced` directory of the base
analysis folder). The same authorized local library is used; no streaming audio
is downloaded.

**Reuse existing research outputs** (they only work for byte-identical source
recordings already present in the configured library):

```sh
.venv-audio/bin/python -m audio_engine.advanced_extract \
  --beat-export research/audio/beat_research/pretrained_beat_benchmark.json \
  --cue-export research/audio/beat_research/cue_benchmark.json
```

**New recordings:** provision the existing separate Beat This and CUE-DETR
environments using their pinned research dependency locks
(`audio_engine/music_ai_requirements.lock.txt` and
`audio_engine/cue_requirements.lock.txt`) and compatible local model checkpoint
files/directories after verifying model licenses. No weights are bundled or
automatically retrieved. MLX research environments are not assumed to work
on Linux.

```sh
# Batch DJ cue inference from the existing CUE-DETR research algorithm.
.venv-cue/bin/python -m audio_engine.advanced_cues \
  --model /local/cue-detr --processor /local/detr-processor \
  --output /local/cue-export.json

# Run after base analysis; opt into periodic scans for new/changed recordings.
.venv-music-ai/bin/python -m audio_engine.advanced_extract \
  --beat-checkpoint /local/beat-this.ckpt --cue-export /local/cue-export.json --watch
```

Omit the cue export to evaluate model downbeats and bar-feature changes alone.
Restart the advanced watcher when model/checkpoint or cue-export files change.
The watcher scans the configured root rather than requesting individual
uploads; failed unchanged inputs are skipped until restart or source/base
revision changes. The optional `--demucs-repo /local/models --demucs-python
/path/to/demucs-python` flags run four-stem separation using a local model
repository and separate interpreter; the original and sum of stems must
reconstruct within 10 ms, at least 20 dB SNR and correlation 0.99 before vocal
RMS estimates are used. Temporary stems are deleted; the research artifact
retains only the envelope. No voice/lyric recognition or stem-isolated DSP
is implied. Check model/package licenses separately.

The experimental planner requires 4 consecutive four-beat bars on both
decks, maximum 70 ms cross-deck predicted drift, p95 <=35 ms, and stretch
within the existing ratio bounds. It scores drift, stretch, candidate cue
and structure proximity and position; vocal collision evidence is optional
and remains unknown if missing. It uses the existing stereo Smooth or Cut
recipes, not a separated-vocal handoff. The structure detector identifies
acoustic changes, **not** verified verse/chorus labels or phrase boundaries.
All scores are research heuristics, not probabilities.

Audio Lab exposes a separate Experimental transition card. Preview jobs use
the existing durable queue, include `mode: "experimental"`, and are bound
to exact artifact and recording revisions. Disabling the flag prevents
submission and retrieval. Missing, invalid or unsupported evidence is not
quietly replaced with a different recording. Baseline remains independently
available. The standard container runs the base audio pipeline; run optional
model inference separately and share the advanced artifact directory.

To compare source-grid geometry on a frozen directed pair manifest:

```sh
MIXLAB_ADVANCED_ENABLED=1 .venv/bin/python -m scripts.benchmark_advanced \
  /local/pairs.json --output /local/advanced-report.json
```

This measures predicted timing only. See [evaluation notes](docs/phase-1f-evaluation.md)
for historical results, limitations and promotion criteria.

### V7 — rendered-audio benchmark (experimental)

Library-wide GPU analysis, measurements of rendered transitions, blind V3/V6/V7
listening sessions and held-out preference learning. Production ranking is
unchanged. See [docs/phase-v7.md](docs/phase-v7.md).
