# Why the two 5/5 transitions stood out

The same smooth four-bar fade was applied to every pair. The two favorites had the highest rhythm and tonal similarity among their respective starting tracks. Each also beat an alternative that had stronger CLAP and EffNet similarity. That makes rhythm and pitch useful candidates for a second pass after discovery.

| Mix | Incoming song | Fit / transition | Rhythm | Tone | Incoming speed change | Cue RMS difference |
|---|---|---|---:|---:|---:|---:|
| Shogun 04 | Voice Over Under | 5/5 | 94 | 89 | +0.3% | −7.8 dB |
| Shogun 06 | The Lift | 4/4 | 85 | 71 | +1.6% | −7.3 dB |
| Shogun 07 | What Happens When Life Breaks Down | 3/2 | 72 | 79 | −1.0% | −8.0 dB |
| Shogun 09 | Ape Side | 3/3 | 73 | 59 | +5.2% | −17.3 dB |
| Fancy Footwork 01 | Getting It Done | 3/4 | 72 | 24 | −3.5% | −3.7 dB |
| Fancy Footwork 05 | Shake It, Don't Break It | 3/3 | 63 | 51 | +0.9% | −15.3 dB |
| Fancy Footwork 08 | Not Updated | 4/5 | 88 | 66 | +2.2% | −1.8 dB |
| Fancy Footwork 11 | Get Down | 5/5 | 89 | 71 | +4.1% | −3.0 dB |

Shogun 04 and 07 had very similar level drops. Their rhythm scores differed by 22 points. Fancy Footwork 11 and 08 were almost tied for rhythm, and the listener gave both transitions 5/5. The one-point difference in song fit remains unexplained. Tempo closeness alone would favor 05 over 11.

Rhythm compares onset activity folded into 16 subdivisions of a four-beat pattern at the actual cues. Tone compares whole-recording pitch-class profiles, so it cannot establish chord alignment at the handoff. Speed change is 100 × (1 / incoming duration ratio − 1). RMS is incoming minus outgoing before blending. The rendered previews also differed in level trajectory. The first and last context windows (1–4 seconds from each edge) fell by 6.0 dB in 04 and 1.5 dB in 11. Measurements use the [saved cue data](song_fit_blind_02.json) and the profile and compare functions in [compatibility.py](../compatibility.py).

There are only two independent starting-song groups here. The new weights are a hypothesis, not a fitted or validated predictor. Use song fit as the primary endpoint and transition quality separately. Shared picks count for each ranker, once per starting song.
