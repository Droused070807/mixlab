# Phase 1F evaluation and promotion gate

## Existing evidence (read from GitHub, not rerun)

- `research/audio/beat_research/phrase_validation_evaluation.json` v9.5c:
  detected boundary mean 4.5/5, control mean 1/5, 7 strong detected examples,
  initial structure gate passed. This is not transition-quality evidence.
- `research/audio/beat_research/structure_validation_evaluation.json` v9.6c:
  baseline 2.50/5, structure challenger 2.83/5, 2 wins / 2 ties / 2 losses
  across six comparisons. Decision **REJECT_DEFAULT_PROMOTION**.
- `audio_engine/benchmarks/pretrained.md`: exploratory pair-ranking results
  favored several encoders over classic scoring on one shared positive pair;
  small, dependent set, not independent confirmation or transition quality.
- `audio_engine/stem_library_validate.py`: prior reconstruction gate uses
  <=10 ms length difference, >=20 dB SNR and >=0.99 correlation. This does
  not establish separation quality or lyric-boundary correctness.

The advanced path adapts MixLab's own research and uses existing upstream
interfaces for Beat This, CUE-DETR and Demucs; no LGPL implementation was
copied. The models and real recordings were not available for execution in
the local coding environment. CI tests use generated fixtures and mock model
outputs; a successful fixture does not demonstrate model quality.

## Candidate gate

1. Exact authorized recording, current base analysis hash, provenance and
   valid monotonically increasing beat/downbeat arrays.
2. Four complete 4/4 bars on both decks, strict source-grid drift and tempo
   limits. Unsupported meter/half-time candidates rejected for now.
3. Separate evidence for structural changes and predicted model cues;
   optional reconstruction-gated vocal activity proxy. No guessed vocalist
   state when stems unavailable.
4. Explicit experimental preview, baseline independent, no automatic
   promotion or recommendation/ranking change.

## Next benchmark (not yet run)

Freeze authorized recordings and ordered pairs before scoring, include
varied tempos/genres and negatives, record model checkpoint digests and
source analysis hashes. Evaluate plan feasibility, input and rendered grid
drift, delay/tempo return, audible vocal collision, continuity, CPU duration
and failed jobs. Use paired randomized listening (same songs, blind placement,
baseline and challenger), separate track fit from execution. Include an
independent test set; report abstentions and uncertainty instead of averaging
only successful renders. Compare an upstream AutoMix engine only after
license/model rights review and obtaining compatible local inputs; no
commercial songs are downloaded.

Promotion requires independently demonstrated improvement in listening
quality without degradation in timing, failures or unacceptable resource
cost. Existing evidence explicitly does not pass that gate. Actual isolated
stem mixing, semantic section labels, half/double-time transitions and
rendered-beat validation remain research tasks.
