"""V7 library-wide benchmark on rendered audio, and blind sessions from it.

plan     choose directed pairs and cues from cached evidence   (CPU)
render   write time-aligned decks and mixes                     (Rubber Band)
measure  measure the rendered audio                             (GPU models)
report   paired V6-minus-V3 measurements, abstentions included
session  randomized blind trials for scripts.blind_listen
results  unblinded outcomes, only after every trial is rated

Every stage resumes. "V3" is the V3 cost applied to V6's eligible candidates,
exactly as in blind round 01, not a historical replay of V3.
"""
import argparse
import hashlib
import json
import math
import os
import random
import secrets
import sqlite3
import tempfile
from pathlib import Path

import numpy as np

from audio_engine import v7_measure, v7_structure
from audio_engine.cue_search_v6 import prepare, rank
from audio_engine.library import analysis_root, input_root
from audio_engine.v7_evidence import file_hash, load_evidence, read_json, state_root, write_json
from audio_engine.v7_render import PREROLL, mix, render_decks
from scripts.listen_v6 import SR, normalize_pair, recording, write_wav

ARMS = ("v3", "v6", "v7")
CUE_KEYS = ("startA", "startB", "duration", "ratio", "bars")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def split_recordings(ids, seed):
    """Hold out whole recordings, so validation never shares a song with development."""
    ids = sorted(ids)
    random.Random(seed).shuffle(ids)
    held = max(2, round(len(ids)/3)) if len(ids) >= 6 else 0
    return {aid: "validation" if i < held else "development" for i, aid in enumerate(ids)}


def pair_split(a, b, split):
    return split[a] if split[a] == split[b] else "cross"


def choose_pairs(ids, split, limit, seed):
    """Spread the budget over recordings and splits before repeating any."""
    pairs = [(a, b) for a in sorted(ids) for b in sorted(ids) if a != b]
    random.Random(seed).shuffle(pairs)
    chosen, used, per_split = [], {}, {}
    while pairs and len(chosen) < limit:
        best = min(pairs, key=lambda p: (used.get(p[0], 0)+used.get(p[1], 0), per_split.get(pair_split(*p, split), 0)))
        pairs.remove(best)
        chosen.append(best)
        for aid in best:
            used[aid] = used.get(aid, 0)+1
        s = pair_split(*best, split)
        per_split[s] = per_split.get(s, 0)+1
    return chosen


def structure_context(cue, sa, sb):
    """Where predicted structure places this cue. Source-side prediction only."""
    def near(result, seconds):
        bar = int(np.argmin(np.abs(np.asarray(result["barTimes"])-seconds)))
        grid = result["phraseGrid"]
        return dict(onPhrase=None if grid["ambiguous"] else (bar-grid["phaseBar"]) % grid["periodBars"] == 0,
                    events=sorted({e["type"] for e in result["events"] if abs(e["bar"]-bar) <= 1}))
    return dict(incomingEntry=near(sb, cue["startB"]), outgoingExit=near(sa, cue["startA"]+cue["duration"]),
                provenance="prediction", verified=False)


def plan(run, limit, lengths, seed, shortlist=3, log=print):
    if (run/"plan.json").exists():
        raise ValueError("Plan already exists; use a new run directory")
    tracks, unavailable = {}, {}
    for path in sorted(analysis_root().glob("*.json")):
        aid = path.stem
        try:
            evidence = load_evidence(aid)
            recording(input_root(), analysis_root(), aid)
            tracks[aid] = dict(prepared=prepare(*evidence), structure=v7_structure.analyze(*evidence),
                               base=evidence[0], hash=digest(evidence))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            unavailable[aid] = str(exc)
    if len(tracks) < 2:
        raise ValueError(f"Need two recordings with complete evidence, found {len(tracks)}: {json.dumps(unavailable)}")
    split = split_recordings(tracks, seed)
    trials, clips = [], {}
    pairs = choose_pairs(tracks, split, limit, seed)
    for number, (a, b) in enumerate(pairs, 1):
        ranked = rank(tracks[a]["prepared"], tracks[b]["prepared"])
        for bars in lengths:
            group = ranked[str(bars)]
            trial = dict(a=a, b=b, bars=bars, split=pair_split(a, b, split), eligible=group["eligible"],
                         arms={}, shortlist=[])
            trials.append(trial)
            if not group["top"]:
                trial["abstained"] = "no eligible cue"
                continue
            picks = [group["baselineTop"][0], *group["top"][:shortlist]]
            preroll = round(min(PREROLL, *(p["startA"] for p in picks)), 3)  # same context in every arm
            keys = []
            for row in picks:
                cue = {k: row[k] for k in CUE_KEYS}
                key = digest([a, b, cue, preroll])[:24]
                clips[key] = dict(a=a, b=b, cue=cue, preroll=preroll,
                                  sourceStructure=structure_context(cue, tracks[a]["structure"], tracks[b]["structure"]))
                keys.append(key)
            trial["arms"] = dict(v3=keys[0], v6=keys[1])
            trial["shortlist"] = sorted(set(keys))
        log(f"PLANNED {number}/{len(pairs)}", flush=True)
    data = dict(version="v7.1", seed=seed, lengths=list(lengths), split=split, trials=trials, clips=clips,
                recordings={aid: dict(title=t["base"].get("title"), artist=t["base"].get("artist"),
                                      duration=t["base"]["duration"], evidence=t["hash"]) for aid, t in tracks.items()},
                unavailable=unavailable, v3Definition="V3 cost on the V6 eligible set", productionPromotion=False)
    write_json(run/"plan.json", data)
    return dict(recordings=len(tracks), unavailable=len(unavailable), pairs=len(pairs), clips=len(clips),
                abstained=sum("abstained" in t for t in trials),
                sameChoice=sum(t["arms"].get("v3") == t["arms"].get("v6") for t in trials if t["arms"]))


def store(path, audio):
    """24-bit FLAC at half scale: decoded sources may exceed full scale."""
    import soundfile as sf
    if float(np.abs(audio).max()) >= 2:
        raise ValueError("Signal too hot to store")
    temporary = path.with_suffix(".tmp")
    sf.write(temporary, audio*.5, SR, format="FLAC", subtype="PCM_24")
    temporary.replace(path)


def fetch(path):
    import soundfile as sf
    audio, rate = sf.read(path, dtype="float32", always_2d=True)
    if rate != SR:
        raise ValueError("Unexpected sample rate")
    return audio*2


def render(run, stretch=None, log=print):
    if stretch is None:
        from audio_engine.preview_dsp import stretch
    data = json.loads((run/"plan.json").read_text())
    (run/"audio").mkdir(exist_ok=True)
    sources, counts = {}, dict(rendered=0, existing=0, failed=0)
    for aid, info in data["recordings"].items():
        if digest(load_evidence(aid)) != info["evidence"]:
            raise ValueError("Evidence changed since planning; make a new plan")
    for key, clip in data["clips"].items():
        paths = [run/"audio"/f"{key}-{part}.flac" for part in ("a", "b", "mix")]
        if (run/"metrics"/(key+".json")).is_file() or all(p.is_file() for p in paths):
            counts["existing"] += 1
            continue
        try:
            for aid in (clip["a"], clip["b"]):
                if aid not in sources:
                    sources[aid] = recording(input_root(), analysis_root(), aid)  # verifies the hash
            (pa, da), (pb, db) = sources[clip["a"]], sources[clip["b"]]
            decks = render_decks(pa, pb, clip["cue"], clip["preroll"], da, db, stretch)
            for path, audio in zip(paths, (*decks, mix(*decks, clip["cue"], clip["preroll"])[0])):
                store(path, audio)
            counts["rendered"] += 1
        except Exception as exc:
            for path in paths:
                path.unlink(missing_ok=True)
            counts["failed"] += 1
            write_json(run/"failures"/(key+".json"), dict(stage="render", error=f"{type(exc).__name__}: {exc}"))
        log(f"RENDER {sum(counts.values())}/{len(data['clips'])}", flush=True)
    return counts


def measure(run, tracker=None, separator=None, keep_decks=False, log=print):
    data = json.loads((run/"plan.json").read_text())
    revision = digest([file_hash(v7_measure.__file__), getattr(tracker, "revision", None), getattr(separator, "revision", None)])
    counts = dict(measured=0, existing=0, missing=0, failed=0)
    for key, clip in data["clips"].items():
        target = run/"metrics"/(key+".json")
        old = read_json(target)
        decks = [run/"audio"/f"{key}-{part}.flac" for part in ("a", "b")]
        if old and (old["revision"] == revision or not all(p.is_file() for p in decks)):
            counts["existing"] += 1
        elif not all(p.is_file() for p in decks):
            counts["missing"] += 1
        else:
            try:
                metrics = v7_measure.measure(*(fetch(p) for p in decks), clip["cue"], clip["preroll"], tracker, separator)
                write_json(target, dict(revision=revision, metrics=metrics))
                counts["measured"] += 1
                if not keep_decks:  # the mix stays for listening
                    for p in decks:
                        p.unlink()
            except Exception as exc:
                counts["failed"] += 1
                write_json(run/"failures"/(key+".json"), dict(stage="measure", error=f"{type(exc).__name__}: {exc}"))
            log(f"MEASURE {sum(counts.values())}/{len(data['clips'])}", flush=True)
    return counts


def load_run(run):
    """Plan plus metrics, with the V7 arm resolved from measured shortlists."""
    data = json.loads((run/"plan.json").read_text())
    rows = {key: read_json(run/"metrics"/(key+".json")) for key in data["clips"]}
    revisions = {r["revision"] for r in rows.values() if r}
    if len(revisions) > 1:
        raise ValueError("Mixed measurement revisions; re-render and measure in a new run")
    metrics = {key: r["metrics"] for key, r in rows.items() if r}
    for trial in data["trials"]:
        # Incomplete shortlists abstain instead of ranking whatever happened to finish.
        if trial["arms"] and all(k in metrics for k in trial["shortlist"]):
            choice = v7_measure.choose_v7([(k, metrics[k]) for k in trial["shortlist"]])
            if choice:
                trial["arms"]["v7"] = choice["clip"]
                trial["v7Choice"] = choice
    return data, metrics


def recording_bootstrap(rows, seed, draws=2000):
    """Resample recordings, because pairs sharing a song are not independent."""
    ids = sorted({x for a, b, _ in rows for x in (a, b)})
    if len(ids) < 6:
        return None
    position = {aid: i for i, aid in enumerate(ids)}
    ia, ib = np.array([position[a] for a, _, _ in rows]), np.array([position[b] for _, b, _ in rows])
    values = np.array([v for *_, v in rows])
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(draws):
        w = np.bincount(rng.integers(len(ids), size=len(ids)), minlength=len(ids))
        weight = w[ia]*w[ib]
        if weight.sum():
            means.append(float(weight@values/weight.sum()))
    return [float(np.percentile(means, q)) for q in (2.5, 97.5)]


def compare(data, metrics, baseline, challenger):
    result = {}
    for name in v7_measure.SCALARS:
        by_pair, wins, losses, unavailable = {}, 0, 0, 0
        for t in data["trials"]:
            arms = [t["arms"].get(x) for x in (baseline, challenger)]
            if not all(arms) or arms[0] == arms[1]:
                continue
            values = [v7_measure.scalars(metrics[k])[name] if k in metrics else None for k in arms]
            if None in values:
                unavailable += 1
                continue
            delta = values[1]-values[0]
            delta = 0. if abs(delta) < 1e-6 else delta  # rounding noise is a tie
            wins, losses = wins+(delta < 0), losses+(delta > 0)
            by_pair.setdefault((t["a"], t["b"]), []).append(delta)
        rows = [(a, b, float(np.mean(v))) for (a, b), v in by_pair.items()]
        result[name] = dict(lowerIsBetter=True, pairs=len(rows), unavailableTrials=unavailable,
                            meanDelta=float(np.mean([r[2] for r in rows])) if rows else None,
                            recordingBootstrap95=recording_bootstrap(rows, data["seed"]) if rows else None,
                            challengerLowerTrials=wins, challengerHigherTrials=losses)
    return result


def report(run):
    data, metrics = load_run(run)
    trials = data["trials"]
    counts = {arm: sum(bool(t["arms"].get(arm)) for t in trials) for arm in ARMS}
    return dict(status="exploratory", trials=len(trials), clipsPlanned=len(data["clips"]), clipsMeasured=len(metrics),
                renderFailures=len(list((run/"failures").glob("*.json"))) if (run/"failures").is_dir() else 0,
                armAvailable=counts, abstained=sum("abstained" in t for t in trials),
                identicalV3V6=sum(bool(t["arms"]) and t["arms"]["v3"] == t["arms"]["v6"] for t in trials),
                v6MinusV3=compare(data, metrics, "v3", "v6"), v7MinusV6=compare(data, metrics, "v6", "v7"),
                notes=["Measurements describe rendered audio, not listening preference.",
                       "V7 selects on these same measurements, so its deltas are expected to be favourable and are not evidence.",
                       "Intervals resample recordings; they are omitted below six recordings.",
                       "Unmeasured and abstained trials are counted, never imputed."],
                productionPromotion=False)


def brief(full):
    """Progress without direction, so a benchmark run cannot prime the listener."""
    hidden = ("v6MinusV3", "v7MinusV6", "notes")
    return {**{k: v for k, v in full.items() if k not in hidden},
            "comparisons": "saved to report.json; hidden until after listening"}


def make_session(run, output, arms, count, split, repeats, seed):
    data, metrics = load_run(run)
    if output.exists():
        raise FileExistsError("Session already exists: "+str(output))
    rng = random.Random(seed)
    usable = [t for t in data["trials"] if t["split"] == split and all(t["arms"].get(x) for x in arms)
              and t["arms"][arms[0]] != t["arms"][arms[1]] and all(t["arms"][x] in metrics for x in arms)
              and all((run/"audio"/f"{t['arms'][x]}-mix.flac").is_file() for x in arms)]
    rng.shuffle(usable)
    chosen, used, lengths = [], {}, {}
    while usable and len(chosen) < count:  # new songs first, then balance lengths
        best = min(usable, key=lambda t: (used.get(t["a"], 0)+used.get(t["b"], 0), lengths.get(t["bars"], 0)))
        usable.remove(best)
        chosen.append(best)
        for aid in (best["a"], best["b"]):
            used[aid] = used.get(aid, 0)+1
        lengths[best["bars"]] = lengths.get(best["bars"], 0)+1
    if not chosen:
        raise ValueError(f"No measured, distinct {arms[0]}/{arms[1]} trials in the {split} split")
    entries = [(i, t, rng.random() < .5) for i, t in enumerate(chosen)]
    # Hidden repeats with sides swapped estimate how consistent one listener is.
    again = [(i, t, not flip) for i, t, flip in rng.sample(entries, min(repeats, len(entries)))]
    rng.shuffle(entries)
    order = entries+again
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary)/"session"
        staging.mkdir()
        public, private, first = [], [], {}
        for index, (source, trial, flip) in enumerate(order):
            keys = [trial["arms"][x] for x in arms]
            signals, _ = normalize_pair([fetch(run/"audio"/f"{k}-mix.flac") for k in keys])
            row = dict(a=trial["a"], b=trial["b"], bars=trial["bars"], split=split, arms={}, repeatOf=first.get(source))
            first.setdefault(source, index)
            names = [None, None]
            for side, (role, key, signal) in enumerate(zip(("baseline", "challenger"), keys, signals)):
                slot = 1-side if flip else side
                names[slot] = f"{index:04d}-{slot+1}.wav"
                write_wav(staging/names[slot], signal)
                (staging/names[slot]).chmod(0o644)
                row["arms"][role] = dict(clip=names[slot], clipId=key, ranker=arms[side], cue=data["clips"][key]["cue"],
                                         sourceStructure=data["clips"][key]["sourceStructure"], measurements=metrics[key])
            public.append(dict(id=index, clips=names))
            private.append(row)
        write_json(staging/"blind-trials.json", dict(trials=public, choices=["A", "B", "tie", "neither"],
                                                     dimension="overall_preference"))
        write_json(staging/"private-results.json", dict(rows=private, armNames=dict(zip(("baseline", "challenger"), arms)),
                                                       seed=seed, split=split, plan=file_hash(run/"plan.json"),
                                                       automation="V6 late exit, no EQ, solo context before the overlap",
                                                       productionPromotion=False))
        staging.chmod(0o755)
        staging.rename(output)
    return dict(trials=len(order), distinct=len(chosen), repeats=len(again), split=split,
                recordings=len({x for t in chosen for x in (t["a"], t["b"])}))


def votes_for(root):
    raw = (root/"blind-trials.json").read_bytes()
    trials = json.loads(raw)["trials"]
    if not (root/"ratings.sqlite").is_file():
        return trials, {}
    with sqlite3.connect(root/"ratings.sqlite") as db:
        return trials, dict(db.execute("SELECT trial, choice FROM votes WHERE session=?",
                                       (hashlib.sha256(raw).hexdigest(),)))


def outcome(trial, row, vote):
    if vote in ("tie", "neither"):
        return vote
    clip = trial["clips"][("A", "B").index(vote)]
    return next(role for role, arm in row["arms"].items() if arm["clip"] == clip)


def results(root):
    trials, votes = votes_for(root)
    if len(votes) < len(trials):  # say nothing about direction until the end
        return dict(status="incomplete", rated=len(votes), total=len(trials), productionPromotion=False)
    private = json.loads((root/"private-results.json").read_text())
    rows = [(private["rows"][t["id"]], outcome(t, private["rows"][t["id"]], votes[t["id"]])) for t in trials]
    outcomes = [o for _, o in rows]
    primary = [(r, o) for r, o in rows if r["repeatOf"] is None]
    counts = {k: sum(o == k for _, o in primary) for k in ("baseline", "challenger", "tie", "neither")}
    n, k = counts["baseline"]+counts["challenger"], max(counts["baseline"], counts["challenger"])
    p = min(1., 2*sum(math.comb(n, i) for i in range(k, n+1))/2**n) if n else None
    repeats = [(outcomes[r["repeatOf"]], o) for r, o in rows if r["repeatOf"] is not None]
    by_length = {}
    for r, o in primary:
        by_length.setdefault(str(r["bars"]), dict.fromkeys(counts, 0))[o] += 1
    return dict(status="complete_exploratory", arms=private["armNames"], split=private["split"], counts=counts,
                byBars=by_length, signTestP=p, recordings=len({x for r, _ in primary for x in (r["a"], r["b"])}),
                repeatAgreement=dict(same=sum(x == y for x, y in repeats), total=len(repeats)),
                limitations=["One listener.", "The sign test treats trials as independent; pairs sharing a song are not."],
                productionPromotion=False)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    commands = {name: sub.add_parser(name) for name in ("plan", "render", "measure", "report", "session", "results")}
    for command in commands.values():
        command.add_argument("run", help="Run name under the V7 state directory, or a path")
    commands["plan"].add_argument("--pairs", type=int, default=30)
    commands["plan"].add_argument("--lengths", type=int, nargs="+", choices=(4, 8, 16, 32), default=[8, 16, 32])
    commands["plan"].add_argument("--seed", type=int, default=20261228)
    commands["measure"].add_argument("--device", default="cuda")
    commands["measure"].add_argument("--no-models", action="store_true", help="DSP only; model metrics stay not_measured")
    commands["measure"].add_argument("--keep-decks", action="store_true")
    commands["report"].add_argument("--show", action="store_true", help="Print comparisons; use after listening")
    commands["session"].add_argument("name")
    commands["session"].add_argument("--arms", nargs=2, choices=ARMS, default=["v3", "v6"])
    commands["session"].add_argument("--trials", type=int, default=12)
    commands["session"].add_argument("--repeats", type=int, default=2)
    commands["session"].add_argument("--split", choices=("development", "validation", "cross"), default="development")
    args = p.parse_args()
    os.umask(0o022)
    root = state_root()
    if args.command == "results":
        path = root/"sessions"/args.run
        print(json.dumps(results(path if path.is_dir() else Path(args.run)), indent=2))
        return
    run = Path(args.run) if Path(args.run).is_absolute() else root/"runs"/args.run
    if args.command == "plan":
        out = plan(run, args.pairs, args.lengths, args.seed)
    elif args.command == "render":
        out = render(run)
    elif args.command == "measure":
        models = (None, None)
        if not args.no_models:
            from audio_engine.v7_evidence import BeatTracker, Separator
            models = BeatTracker(device=args.device), Separator(device=args.device)
        out = measure(run, *models, keep_decks=args.keep_decks)
    elif args.command == "session":
        out = make_session(run, root/"sessions"/args.name, args.arms, args.trials, args.split, args.repeats,
                           secrets.randbits(63))
    else:
        out = report(run)
        write_json(run/"report.json", out)
        if not args.show:
            out = brief(out)
    print(json.dumps(out, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
