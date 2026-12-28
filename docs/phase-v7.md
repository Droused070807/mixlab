# V7: generalization and rendered-audio intelligence

Experimental and isolated: no production ranker, API route or default changed.

**Status: implemented and tested on generated audio. Not yet run on the real
music library, on a GPU, or with trained model weights.** There are no V7
listening or library benchmark results yet, and none are implied here.

## Run it (Windows, existing containers)

```powershell
cd C:\Users\davem\mixlab
git pull
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\v7.ps1 doctor              # anything marked MISSING blocks a stage
.\scripts\v7.ps1 analyze             # new recordings only; safe to repeat
.\scripts\v7.ps1 benchmark round-02
.\scripts\v7.ps1 listen round-02 blind-02
.\scripts\v7.ps1 results blind-02    # refuses until every trial is rated
```

The page opens on port 8880, so the Listening Lab on 8879 is untouched. The
base spectral analysis still comes from the existing worker; recordings it has
not reached are listed under `awaitingBaseAnalysis`. GPU steps run in `mixlab-ai-v7`, made once from the
existing `mixlab-ai` container so it can share the worker's `/state`; pass
`-Rebuild` after changing `mixlab-ai`.

## What each part does

| File | Purpose |
| --- | --- |
| `audio_engine/v7_evidence.py` | Discovers the library, runs Beat This! and Demucs, caches each separately by recording and loaded-weight hash |
| `audio_engine/v7_structure.py` | Predicts boundaries, phrase phase, recurring sections, builds, drops, breakdowns, vocal entrances and exits |
| `audio_engine/v7_render.py` | Renders the decks separately; same late-exit automation as V6 plus up to 8 s of solo context |
| `audio_engine/v7_measure.py` | Measures the rendered decks and mix |
| `scripts/v7_benchmark.py` | Plan, render, measure, report, blind session, results |
| `scripts/v7_preference.py` | Preference learning with recordings held out |
| `scripts/build_catalog.py` | Builds the missing DuckDB catalogs from your own metadata file |

## Measurements

Source grids and cue scores are never used as measurements. Anything that
could not be measured is `not_measured` or `insufficient_evidence`, not zero.

| Measurement | Basis | Main limitation |
| --- | --- | --- |
| Beat lag and drift | Onset correlation between rendered decks | Searches +/-100 ms, so it cannot see a whole-beat or wrong-downbeat error |
| Beat lag and drift, second opinion | Beat This! on rendered decks | Model prediction |
| Vocal collision | Demucs on each rendered deck, then the fader | Stem estimate. Reported with a range across thresholds; reconstruction SNR is not separation quality |
| Bass collision and cancellation | Signal below 150 Hz on each deck | Says both are loud, not that it sounds bad |
| Loudness continuity | BS.1770 K-weighting, ungated | A deliberate drop also counts as a jump |
| Energy continuity | Loudness per bar | Same |
| Clipping | Sample and 4x true peak of the unlimited sum | Previews are level-matched afterwards |
| Discontinuity | Clicks and spectral change at entry, fade and exit, ranked against the rest of the clip | Spectral change may be intended |

`v7` is an extra arm that renders the V3 pick and the top three V6 cues, then
keeps the best-measuring one. Its weights are hand-set and unvalidated. It
selects on the same measurements the report shows, so only blind listening can
support it.

## Evaluation rules

- With six or more recordings, a third are held out whole. Pairs that mix the
  two groups are labelled `cross` and never used for learning.
- "V3" means the V3 cost on V6's eligible set, as in blind round 01.
- V7 clips add solo context before the overlap, so their votes should not be
  pooled with round 01.
- Sessions prefer unused songs, shuffle sides and order, and add hidden swapped
  repeats to check listener consistency. Partial tallies are never shown.
- Preference learning needs 30 decisive development votes over 8 recordings,
  then 12 validation votes. It must beat both chance and "always pick the arm
  that won in development". It never promotes itself.

## Structure models reviewed (28 December 2026)

Repository license files and READMEs were read; no code was copied.

| Project | License | Decision |
| --- | --- | --- |
| Beat This! | MIT, code and weights | Used, without the madmom DBN |
| Demucs | MIT code. Its README says the weights' license is **not clear**, citing research-only MusDB data | Used for local research. Resolve before any commercial release |
| CUE-DETR | MIT, repository and model page | Existing adapter kept, now with `--device cuda`. Trained on EDM cues, so not assumed to suit hip-hop or pop |
| All-In-One | MIT code; weight license not stated. Requires madmom, whose model files are CC BY-NC-SA 4.0 | Best source of verse/chorus labels, but not adopted: non-commercial dependency |
| SongFormer | CC BY 4.0 repository | Not adopted yet. Check its feature extractors first: MuQ's published weights are CC BY-NC 4.0 |

V7 therefore reports similarity letters and acoustic events, not verse or
chorus names. For checked labels, write an annotation file and score against it:

```json
{"audioId": "<sha256>", "annotator": "name", "events": [{"type": "drop", "seconds": 61.4}]}
```

`python -m audio_engine.v7_structure AUDIO_ID --annotations FILE`

## Production blockers

- **DuckDB catalog.** The original source file is not recorded anywhere in the
  repository, so its contents cannot be recreated. Given a CSV or Parquet file
  with Spotify-style columns, `python -m scripts.build_catalog FILE` builds both
  databases. Invalid values become unknown.
- **Import to recommendation.** Tested from imported track identities through
  catalog metadata to recommendations, with generated data. Live Spotify
  sign-in has not been tested.
- **Integration.** Deliberately not started: V7 has no validation result yet.
