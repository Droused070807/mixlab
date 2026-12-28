"""Experimental preference learning from blind V7 sessions. Never promotes.

python -m scripts.v7_preference SESSION [SESSION ...]

Fits a ridge logistic model on paired differences of rendered-audio
measurements and predicted-structure context. Development sessions choose the
penalty by leaving recordings out; validation sessions, whose recordings are
disjoint, are scored once. Ties, "neither" and hidden repeats are not trained on.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from audio_engine.v7_measure import SCALARS, scalars
from scripts.v7_benchmark import outcome, votes_for

CONTEXT = ("entryOnPhrase", "exitOnPhrase", "stretch")
FEATURES = (*SCALARS, *CONTEXT)
SCALE = np.array([scale for _, scale in SCALARS.values()]+[1., 1., .08])
PENALTIES = (.3, 1., 3., 10., 30.)
MIN_DEVELOPMENT, MIN_VALIDATION, MIN_RECORDINGS = 30, 12, 8


def features(arm):
    values = scalars(arm["measurements"])
    context = arm["sourceStructure"]
    phrase = [context[k]["onPhrase"] for k in ("incomingEntry", "outgoingExit")]
    row = [*(values[k] for k in SCALARS), *(None if x is None else float(x) for x in phrase),
           abs(float(np.log(arm["cue"]["ratio"])))]
    return np.array([np.nan if v is None else v for v in row], float)/SCALE


def load(sessions):
    """Only finished sessions count, so partial results cannot steer listening."""
    rows, skipped, seen = [], [], set()
    for root in sessions:
        trials, votes = votes_for(root)
        if len(votes) < len(trials):
            skipped.append(root.name)
            continue
        private = json.loads((root/"private-results.json").read_text())
        for t in trials:
            row = private["rows"][t["id"]]
            result = outcome(t, row, votes[t["id"]])
            clips = tuple(row["arms"][k]["clipId"] for k in ("baseline", "challenger"))
            if row["repeatOf"] is not None or result in ("tie", "neither") or frozenset(clips) in seen:
                continue
            seen.add(frozenset(clips))
            x = features(row["arms"]["challenger"])-features(row["arms"]["baseline"])
            rows.append(dict(recordings={row["a"], row["b"]}, split=row["split"], x=x, y=float(result == "challenger")))
    return rows, skipped


def fit(x, y, penalty):
    """No intercept: swapping the two clips must exactly invert the prediction."""
    w = np.zeros(x.shape[1])
    for _ in range(50):
        p = 1/(1+np.exp(-np.clip(x@w, -30, 30)))
        step = np.linalg.solve((x.T*(p*(1-p)))@x+penalty*np.eye(len(w)), x.T@(p-y)+penalty*w)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w


def log_loss(w, x, y):
    p = np.clip(1/(1+np.exp(-np.clip(x@w, -30, 30))), 1e-9, 1-1e-9)
    return -(y*np.log(p)+(1-y)*np.log(1-p))


def cross_validate(rows, x, y, penalty):
    """Hold out each recording in turn and drop every pair that touches it."""
    losses = []
    for aid in sorted(set().union(*(r["recordings"] for r in rows))):
        held = np.array([aid in r["recordings"] for r in rows])
        partners = set().union(*(r["recordings"] for r, h in zip(rows, held) if h))
        train = np.array([not (r["recordings"] & partners) for r in rows])
        if train.sum() >= 5:
            losses.extend(log_loss(fit(x[train], y[train], penalty), x[held], y[held]))
    return float(np.mean(losses)) if losses else None


def learn(rows, skipped=()):
    development = [r for r in rows if r["split"] == "development"]
    validation = [r for r in rows if r["split"] == "validation"]
    recordings = set().union(*(r["recordings"] for r in development)) if development else set()
    held = set().union(*(r["recordings"] for r in validation)) if validation else set()
    base = dict(developmentVotes=len(development), validationVotes=len(validation), developmentRecordings=len(recordings),
                incompleteSessionsIgnored=list(skipped), productionPromotion=False)
    if recordings & held:
        raise ValueError("Development and validation share recordings; use sessions from one plan")
    if len(development) < MIN_DEVELOPMENT or len(recordings) < MIN_RECORDINGS:
        return dict(base, status="insufficient_development_feedback",
                    needed=dict(votes=MIN_DEVELOPMENT, recordings=MIN_RECORDINGS))
    x, y = np.array([r["x"] for r in development]), np.array([r["y"] for r in development])
    # Drop features missing anywhere, including validation, rather than impute.
    usable = np.isfinite(x).all(0) & (np.ptp(np.nan_to_num(x), axis=0) > 0)
    if validation:
        usable &= np.isfinite([r["x"] for r in validation]).all(0)
    names = [n for n, u in zip(FEATURES, usable) if u]
    if not names:
        return dict(base, status="no_usable_features")
    x = x[:, usable]
    scores = {p: cross_validate(development, x, y, p) for p in PENALTIES}
    if None in scores.values():
        return dict(base, status="insufficient_independent_recordings")
    penalty = min(scores, key=scores.get)
    w = fit(x, y, penalty)
    result = dict(base, status="development_only", penalty=penalty, features=names,
                  droppedFeatures=[n for n, u in zip(FEATURES, usable) if not u],
                  weights={n: float(v) for n, v in zip(names, w)},
                  developmentCvLogLoss=scores[penalty], chanceLogLoss=float(np.log(2)))
    if len(validation) < MIN_VALIDATION:
        return dict(result, needed=dict(validationVotes=MIN_VALIDATION))
    vx, vy = np.array([r["x"] for r in validation])[:, usable], np.array([r["y"] for r in validation])
    # The honest rival is "always prefer the arm that won in development".
    rate = (y.sum()+1)/(len(y)+2)
    constant = float(np.mean(-(vy*np.log(rate)+(1-vy)*np.log(1-rate))))
    loss = float(np.mean(log_loss(w, vx, vy)))
    return dict(result, status="validated_once_exploratory", validationLogLoss=loss, constantArmLogLoss=constant,
                validationAccuracy=float(np.mean((vx@w > 0) == vy)),
                beatsBaselines=bool(loss < min(constant, np.log(2))))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sessions", nargs="+", type=Path)
    args = p.parse_args()
    print(json.dumps(learn(*load(args.sessions)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
