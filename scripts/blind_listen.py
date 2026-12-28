"""Serve a local blind listening session: python -m scripts.blind_listen RUN_DIR."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>MixLab Listening Lab</title>
<style>body{background:#101512;color:#eee;font:16px system-ui;max-width:680px;margin:48px auto;padding:20px}audio{width:100%}section{background:#202923;padding:20px;border-radius:16px;margin:16px 0}button{padding:12px;margin:5px;border:0;border-radius:8px;cursor:pointer}button:disabled{opacity:.4}small{color:#aab9ae}label{margin-right:12px}input[type=number]{width:64px;padding:6px}</style>
<h1>Listening Lab</h1><p id=progress></p><main id=panel></main><p id=error role=alert></p>
<script>
let trials=[],done=[],current;
const ISSUES=[['timing','Off beat'],['vocals','Vocal clash'],['bass','Muddy bass'],['energy','Energy drop'],['abrupt','Abrupt'],['wrong_moment','Wrong moment']];
function extra(){const o={issues:[...document.querySelectorAll('.issue:checked')].map(c=>c.value)};[0,1].forEach(i=>{const v=document.querySelector('#score'+i).value;if(v!=='')o['score'+'AB'[i]]=Math.round(Number(v))});return o}
async function start(){const r=await fetch('/session');if(!r.ok)throw Error('Session unavailable');const s=await r.json();trials=s.trials;done=s.done;show()}
function show(){current=trials.find(t=>!done.includes(t.id));document.querySelector('#progress').textContent=done.length+' / '+trials.length+' rated';const p=document.querySelector('#panel');p.replaceChildren();if(!current){p.textContent='Session complete.';return}
current.clips.forEach((clip,i)=>{const s=document.createElement('section');const h=document.createElement('h2');h.textContent='Transition '+(i?'B':'A');const a=document.createElement('audio');a.controls=true;a.src='/clip/'+encodeURIComponent(clip);a.onplay=()=>document.querySelectorAll('audio').forEach(x=>{if(x!==a)x.pause()});a.addEventListener('ended',()=>heard(i));a.addEventListener('timeupdate',()=>{if(a.duration&&a.currentTime>a.duration*.6)heard(i)});s.append(h,a);
const score=document.createElement('label');score.textContent='Score 0-10 (optional) ';const n=document.createElement('input');n.type='number';n.min=0;n.max=10;n.step=1;n.id='score'+i;score.append(n);s.append(score);
const box=document.createElement('p');for(const [k,v] of ISSUES){const l=document.createElement('label');const c=document.createElement('input');c.type='checkbox';c.className='issue';c.value='AB'[i]+':'+k;l.append(c,' '+v+' ');box.append(l)}s.append(box);p.append(s)});
const played=new Set();function heard(i){played.add(i);if(played.size===2)p.querySelectorAll('button').forEach(b=>b.disabled=false)}
const label=document.createElement('p');label.textContent='Which transition sounds better overall? (Unlocks after you have heard most of both.)';p.append(label);
for(const [name,value] of [['A','A'],['B','B'],['Tie','tie'],['Neither','neither']]){const b=document.createElement('button');b.textContent=name;b.disabled=true;b.onclick=async()=>{p.querySelectorAll('button').forEach(x=>x.disabled=true);try{const r=await fetch('/vote',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:current.id,choice:value,...extra()})});if(!r.ok)throw Error('Vote not saved');done.push(current.id);show()}catch(e){document.querySelector('#error').textContent=e.message;p.querySelectorAll('button').forEach(x=>x.disabled=false)}};p.append(b)}}
start().catch(e=>document.querySelector('#error').textContent=e.message)
</script>"""


ISSUES=[side+":"+issue for side in "AB" for issue in ("timing","vocals","bass","energy","abrupt","wrong_moment")]


def session(root):
    raw=(root/"blind-trials.json").read_bytes()
    trials=json.loads(raw)["trials"]
    ids=set()
    for t in trials:
        if type(t["id"]) is not int or t["id"] in ids or len(set(t["clips"]))!=2:
            raise ValueError("Invalid trial")
        ids.add(t["id"])
        for clip in t["clips"]:
            if not re.fullmatch(r"[0-9]{4}-[12]\.wav",clip) or not (root/clip).resolve().is_relative_to(root) or not (root/clip).is_file():
                raise ValueError("Invalid clip")
    return hashlib.sha256(raw).hexdigest(),trials


def database(root):
    db=sqlite3.connect(root/"ratings.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS votes (session TEXT, trial INTEGER, choice TEXT, PRIMARY KEY(session,trial))")
    db.execute("CREATE TABLE IF NOT EXISTS details (session TEXT, trial INTEGER, detail TEXT, PRIMARY KEY(session,trial))")
    return db


def details(vote):
    """Optional 0-10 scores and reasons; the forced choice stays the main result."""
    result={}
    for side in ("scoreA","scoreB"):
        value=vote.get(side)
        if value is None:continue
        if type(value) is not int or not 0<=value<=10:raise ValueError("Invalid score")
        result[side]=value
    issues=vote.get("issues",[])
    if type(issues) is not list or any(i not in ISSUES for i in issues):raise ValueError("Invalid issue")
    if issues:result["issues"]=sorted(set(issues))
    return result


def summarize(root):
    key,trials=session(root)
    rows=json.loads((root/"private-results.json").read_text())["rows"]
    counts={"baseline":0,"challenger":0,"tie":0,"neither":0}
    with database(root) as db:
        votes=dict(db.execute("SELECT trial,choice FROM votes WHERE session=?",(key,)))
    if len(votes)<len(trials):  # a partial tally would unblind the listener
        return {"status":"incomplete","rated":len(votes),"total":len(trials),"productionPromotion":False}
    for t in trials:
        choice=votes[t["id"]]
        if choice in ("tie","neither"):counts[choice]+=1;continue
        clip=t["clips"][choice=="B"]
        arms=rows[t["id"]]["arms"]
        matches=[name for name,arm in arms.items() if arm.get("clip")==clip]
        if len(matches)!=1:raise ValueError("Invalid private mapping")
        counts[matches[0]]+=1
    return {"counts":counts,"rated":sum(counts.values()),"total":len(trials),"productionPromotion":False}


def serve(root,port,bind="127.0.0.1"):
    key,trials=session(root)
    ids={t["id"] for t in trials}
    clips={c for t in trials for c in t["clips"]}
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,body,kind="application/json"):
            self.send_response(status);self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store")
            self.end_headers();self.wfile.write(body)
        def obj(self,status,value):
            self.send(status,json.dumps(value).encode())
        def do_GET(self):
            if self.path=="/":self.send(200,PAGE.encode(),"text/html; charset=utf-8")
            elif self.path=="/session":
                with database(root) as db:
                    done=[r[0] for r in db.execute("SELECT trial FROM votes WHERE session=?",(key,))]
                self.obj(200,{"trials":trials,"done":done})
            elif self.path.startswith("/clip/") and self.path[6:] in clips:
                self.send(200,(root/self.path[6:]).read_bytes(),"audio/wav")
            else:self.obj(404,{"error":"Not found"})
        def do_POST(self):
            try:
                if self.path!="/vote" or self.headers.get("Origin")!=f"http://127.0.0.1:{port}":raise ValueError()
                n=int(self.headers.get("Content-Length",0))
                if not 0<n<=2048:raise ValueError()
                vote=json.loads(self.rfile.read(n))
                if type(vote["id"]) is not int or vote["id"] not in ids or vote["choice"] not in ("A","B","tie","neither"):raise ValueError()
                detail=details(vote)
                with database(root) as db:
                    db.execute("INSERT INTO votes VALUES (?,?,?)",(key,vote["id"],vote["choice"]))
                    if detail:db.execute("INSERT INTO details VALUES (?,?,?)",(key,vote["id"],json.dumps(detail)))
                self.obj(200,{"saved":True})
            except sqlite3.IntegrityError:self.obj(409,{"error":"Already rated"})
            except (ValueError,KeyError,TypeError):self.obj(400,{"error":"Invalid vote"})
    print(f"http://127.0.0.1:{port}")
    HTTPServer((bind,port),Handler).serve_forever()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("--port",type=int,default=8878)
    p.add_argument("--bind",choices=("127.0.0.1","0.0.0.0"),default="127.0.0.1",
                   help="Container use only: publish the port to host loopback")
    p.add_argument("--summary",action="store_true")
    a=p.parse_args()
    root=a.root.resolve()
    if a.summary:print(json.dumps(summarize(root),indent=2))
    else:serve(root,a.port,a.bind)
