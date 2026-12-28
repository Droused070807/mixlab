"""Research-only preference model. No production promotion.
Run: python -m scripts.preference_learning RUN_DIR [RUN_DIR ...]
"""
import argparse
import json
import math
import random
from pathlib import Path
from contextlib import closing
from scripts.blind_listen import session, database

FEATURES = ("rmsDbFS", "samplePeakDbFS", "fullScaleSamples", "energyRange")


def features(arm):
    m = arm["metrics"]
    windows = m["oneSecondRmsDbFS"]
    values = [m["rmsDbFS"]/20, m["samplePeakDbFS"]/10,
              math.log1p(m["fullScaleSamples"])/10,
              (max(windows)-min(windows))/20]
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Nonfinite features")
    return values


def load(roots):
    examples = {}
    for root in roots:
        root = root.resolve()
        key, trials = session(root)
        rows = json.loads((root/"private-results.json").read_text())["rows"]
        with closing(database(root)) as db:
            votes = dict(db.execute("SELECT trial,choice FROM votes WHERE session=?", (key,)))
        for t in trials:
            choice = votes.get(t["id"])
            if choice not in ("A","B"):
                continue
            row = rows[t["id"]]
            arms = row["arms"]
            ordered = [next(v for v in arms.values() if v.get("clip")==c) for c in t["clips"]]
            x = [a-b for a,b in zip(features(ordered[0]),features(ordered[1]))]
            examples[(key,t["id"])] = (tuple(sorted((row["a"],row["b"]))),x,int(choice=="A"))
    return list(examples.values())


def sigmoid(z):
    return 1/(1+math.exp(-max(-40,min(40,z))))


def fit(rows, penalty=2.0):
    w = [0.0]*len(FEATURES)
    for _ in range(600):
        g = [penalty*v for v in w]
        for _,x,y in rows:
            e = sigmoid(sum(a*b for a,b in zip(w,x)))-y
            for i,v in enumerate(x):
                g[i] += e*v
        for i in range(len(w)):
            w[i] -= .1*g[i]/max(1,len(rows))
    return w


def probability(w,x):
    return sigmoid(sum(a*b for a,b in zip(w,x)))


def evaluate(rows,seed=20261227):
    # Group by connected recordings so neither recording leaks across splits.
    groups=[]
    for row in rows:
        ids=set(row[0])
        merged=[row]
        remaining=[]
        for existing_ids,existing_rows in groups:
            if ids & existing_ids:
                ids |= existing_ids
                merged.extend(existing_rows)
            else:
                remaining.append((existing_ids,existing_rows))
        groups=remaining+[(ids,merged)]
    random.Random(seed).shuffle(groups)
    if len(rows)<40 or len(groups)<5:
        return {"status":"insufficient_independent_feedback","decisiveVotes":len(rows),"recordingGroups":len(groups),"productionPromotion":False}
    cut=max(1,len(groups)//4)
    test=[r for _,rs in groups[:cut] for r in rs]
    train=[r for _,rs in groups[cut:] for r in rs]
    if len(train)<30 or len(test)<10:
        return {"status":"insufficient_split","train":len(train),"test":len(test),"productionPromotion":False}
    w=fit(train)
    predictions=[(probability(w,x),y) for _,x,y in test]
    loss=sum(-math.log(max(1e-12,p if y else 1-p)) for p,y in predictions)/len(test)
    return {"status":"research_only","features":FEATURES,"weights":w,"train":len(train),"test":len(test),
            "heldoutLogLoss":loss,"chanceLogLoss":math.log(2),"beatsChance":loss<math.log(2),
            "productionPromotion":False}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("roots",nargs="+",type=Path)
    args=p.parse_args()
    print(json.dumps(evaluate(load(args.roots)),indent=2,allow_nan=False))
