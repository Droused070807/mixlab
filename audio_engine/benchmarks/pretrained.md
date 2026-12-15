# Music similarity listening study

The primary outcome is the ranking of the five pairs in [song_fit_01.json](song_fit_01.json) by song fit. The only 3/5 pair is Hologram Crush → Free Your Mind. The other four scored 2/5. A win means the model placed the 3 above a 2. All four comparisons share a single example. A random ranking would put that example first one time in five. The original MixLab scores were saved before feedback. No transition-quality rating is used.

The separate check compares the listener-approved Chromeo → Prospa transition with the two explicitly disliked pairings from [overlap_v1.json](overlap_v1.json). Approval of the complete transition is only a proxy for song fit. This is an exploratory check, not another numeric label or an independent validation set.

## Protocol

Each model receives the original recordings decoded to mono by FFmpeg. The input hashes must match the benchmark. The track representation averages three unit vectors for ten-second excerpts centered at 25%, 50% and 75% of track length, then normalizes again. The cue representation takes ten seconds centered on each source overlap, shifted inward at file boundaries. Source excerpts have no time stretching, filtering or transition effects. Cosine similarity is symmetric, so it cannot distinguish transition direction. Compare ranks within each model. Similarity magnitudes are neither probabilities nor calibrated across models.

* [Discogs-EffNet and MSD MusiCNN](https://essentia.upf.edu/models.html) provide complementary music style and auto-tagging embeddings. The runner approximates the [Essentia mel frontend](https://github.com/MTG/essentia/blob/master/src/algorithms/spectral/tensorflowinputmusicnn.cpp) with NumPy and librosa. It averages five evenly spaced patches per excerpt.
* [MERT-v1-95M](https://huggingface.co/m-a-p/MERT-v1-95M) uses the compatible HuBERT backbone with strict checkpoint loading. Average the 12 transformer layer outputs across time and layers.
* [CLAP Music & Speech](https://huggingface.co/laion/larger_clap_music_and_speech) uses its projected audio representation. A [human similarity study](https://transactions.ismir.net/articles/341/files/6a5f581690920.pdf#page=13) motivated testing CLAP and MERT. Its human similarity task differs from DJ compatibility.

## Reproduction

From the repository root use Python 3.12 with FFmpeg, tensorflow 2.22.0, torch 2.15.0, transformers 4.57.6, librosa 1.0.1 and numpy 2.5.5. The model directory defaults to /tmp/mixlab-models. Set MIXLAB_MODELS to change it. The only required data files there are the two frozen graphs and the two checkpoint directories. Each checkpoint directory needs config.json, preprocessor_config.json and pytorch_model.bin renamed weights.bin.

| File | Source revision or digest |
|---|---|
| [discogs-effnet-bs1-1.pb](https://essentia.upf.edu/models/feature-extractors/discogs-effnet/discogs-effnet-bs1-1.pb) | SHA256 58a577a603669b922589179bd85ae06031fe642ffcc0ee873d2d79fbfc0ff8e5 |
| [msd-musicnn-1.pb](https://essentia.upf.edu/models/feature-extractors/musicnn/msd-musicnn-1.pb) | SHA256 cdea0722bcee7f731286843f2233e3aa69887bb5c3e2dce011eff55f38d04f3e |
| mert | m-a-p/MERT-v1-95M revision 12af15fef9d0ac838c3f475bfbbf26d2060dd4f5 |
| clap | laion/larger_clap_music_and_speech revision 195c3a3e68faebb3e2088b9a79e79b43ddbda76b |

```sh
for model in discogs-effnet-bs1-1 msd-musicnn-1 mert clap summarize
do
  python -m audio_engine.evaluate_song_fit "$model" || exit 1
done
```

The final command writes [per-pair scores](pretrained_results.json). The original app scores use the 0–100 scale. All model scores are cosine similarities. No production rankings are changed.

## Findings

All four encoders ranked Hologram Crush → Free Your Mind first on both representations. MixLab ranked it joint last. All four ranked the approved reference above the two prior disliked pairs with three excerpts per track. Discogs-EffNet and CLAP kept that ordering at the cue sections. MERT and MusiCNN each put Try to Catch Me → Don't Stop! above the reference at the cues.

The cue results are sensitive. The preferred numeric pair cleared the next best by only 0.0028 for Discogs-EffNet and 0.0052 for CLAP. Start with track-level Discogs-EffNet as an experimental challenger because of its small model size. Keep CLAP as a second opinion. Use new blinded comparisons with fixed starting tracks, including candidates on which the models disagree. Keep ratings for pair fit and transition execution separate.
