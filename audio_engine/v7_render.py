"""Render one cue as separate, time-aligned decks plus their exact sum.

Same late-exit automation as the V6 listening rounds. V7 adds solo context
before the overlap, so the entrance and loudness change can be heard and
measured. Keeping the decks apart is what makes collision measurable.
"""
import numpy as np

from scripts.listen_v6 import SR, TAIL, decode, require_length, validate_cue

PREROLL = 8.
FADE = .125      # final fraction of the overlap over which A leaves
ENTRY = .03      # seconds for B to reach full level


def gains(pre, overlap, total):
    """Linear automation for both decks over the whole clip."""
    a = np.zeros(total, np.float32)
    b = np.zeros(total, np.float32)
    a[:pre] = 1
    a[pre:pre+overlap] = np.clip((1-np.linspace(0, 1, overlap, dtype=np.float32))/FADE, 0, 1)
    b[pre:] = np.clip(np.arange(total-pre, dtype=np.float32)/(SR*ENTRY), 0, 1)
    edge = min(round(.01*SR), overlap//2)
    ramp = np.linspace(0, 1, edge, dtype=np.float32)
    for g in (a, b):
        g[:edge] *= ramp
        g[-edge:] *= ramp[::-1]
    return a, b


def layout(cue, preroll):
    pre, overlap = round(preroll*SR), round(cue["duration"]*SR)
    total = pre+overlap+round(TAIL*SR)
    return pre, overlap, total


def render_decks(path_a, path_b, cue, preroll, duration_a, duration_b, stretch, decoder=decode):
    """Post-stretch, pre-fader decks on one timeline. Never pads missing source."""
    start_a, start_b, duration, ratio = validate_cue(cue, cue["bars"], duration_a, duration_b)
    if not 0 <= preroll <= start_a:
        raise ValueError("Pre-roll outside source recording")
    pre, overlap, total = layout(cue, preroll)
    begin, length = start_a-preroll, preroll+duration
    a = require_length(decoder(path_a, begin, min(length+.02, duration_a-begin)), pre+overlap)
    source = decoder(path_b, start_b, min((duration+TAIL)/ratio+.02, duration_b-start_b))
    b = require_length(stretch(source, ratio), total-pre)
    deck_a, deck_b = np.zeros((total, 2), np.float32), np.zeros((total, 2), np.float32)
    deck_a[:pre+overlap], deck_b[pre:] = a, b
    return deck_a, deck_b


def mix(deck_a, deck_b, cue, preroll):
    pre, overlap, total = layout(cue, preroll)
    if len(deck_a) != total or len(deck_b) != total:
        raise ValueError("Deck length does not match cue")
    ga, gb = gains(pre, overlap, total)
    left, right = deck_a*ga[:, None], deck_b*gb[:, None]
    return left+right, left, right
