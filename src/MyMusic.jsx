import {useEffect,useMemo,useState} from 'react';
import {importPlaylist} from './services/spotify.js';
import {enrichAndResolve,resolveAudio} from './services/localCatalog.js';
import {audioStatusLabel} from './services/recordingIdentity.js';
import {importPairs,pairKey,songKey,id,artist,library,ready,suggestions} from './services/myMusic.js';

function read(key) {
  try {return JSON.parse(localStorage.getItem(key)) || []} catch {return []}
}
function Song({track}) {
  return track.spotifyId ? <a className="hover:text-accent" target="_blank" rel="noreferrer"
    href={'https://open.spotify.com/track/'+encodeURIComponent(track.spotifyId)}>{track.name} ↗</a> : track.name;
}

export default function MyMusic({tracks,onOpenAudio}) {
  const [extras,setExtras]=useState(()=>read('mixlab.favorites'));
  const [votes,setVotes]=useState(()=>read('mixlab.pairs'));
  const [input,setInput]=useState('');
  const [audio,setAudio]=useState(null);
  const [selected,select]=useState('');
  const [second,choose]=useState('');
  const [url,setUrl]=useState('');
  const [busy,setBusy]=useState(false);
  const [message,say]=useState('');
  const pool=useMemo(()=>library(tracks,extras),[tracks,extras]);
  useEffect(()=>{
    const controller=new AbortController();
    setAudio(null);
    resolveAudio(pool,controller.signal)
      .then(data=>{if(!controller.signal.aborted)setAudio(data)})
      .catch(()=>{if(!controller.signal.aborted)setAudio(false)});
    return ()=>controller.abort();
  },[pool]);
  const playable=audio?audio.filter(t=>t.audioResolution.status==='linked'):[];
  const review=audio?audio.filter(t=>['candidate','ambiguous'].includes(t.audioResolution.status)):[];
  const counts=new Map();
  for(const t of pool) if(artist(t)) counts.set(artist(t),(counts.get(artist(t))||0)+1);
  const top=[...counts].sort((a,b)=>b[1]-a[1]).slice(0,5);
  const seed=pool.find(t=>id(t)===selected)||pool.find(ready)||pool[0];
  const matches=suggestions(seed,pool,votes);
  const partner=pool.find(t=>id(t)===second && t!==seed);
  function save(next) {
    try {localStorage.setItem('mixlab.pairs',JSON.stringify(next));setVotes(next);return true}
    catch {say('Browser storage is full. Changes could not be saved.')}
  }
  function rate(b,good) {
    save([{a:seed,b,good},...votes.filter(v=>pairKey(v.a,v.b)!==pairKey(seed,b))]);
    choose('');
  }
  async function add() {
    setBusy(true);
    try {
      const list=await importPlaylist(url,n=>say('Read '+n+' tracks…'));
      say('Checking tempo and key…');
      const result=await enrichAndResolve(list).catch(()=>({tracks:list}));
      const next=library(extras,result.tracks);
      localStorage.setItem('mixlab.favorites',JSON.stringify(next));
      setExtras(next);setUrl('');say(next.length-extras.length+' new favorites saved in this browser.');
    } catch(e){say(e.message)} finally {setBusy(false)}
  }
  return <main className="mx-auto max-w-6xl space-y-5 px-5 py-7">
    <div className="label text-accent">Studio + favorite playlists</div>
    <h1 className="text-3xl font-bold">My Music</h1>
    <div className="grid gap-3 sm:grid-cols-3">
      {[[pool.length,'Unique tracks'],[pool.filter(ready).length,'With BPM and key'],[audio?playable.length:audio===null?'…':'Offline','Linked local audio']].map(([n,label])=>
        <div className="panel" key={label}><div className="text-3xl font-bold text-accent">{n}</div><span className="text-sm text-muted">{label}</span></div>)}
    </div>
    <p className="text-sm text-muted">{top.map(([name,count])=>name+' · '+count).join('     /     ')}</p>
    <div className="grid items-start gap-5 lg:grid-cols-[2fr_1fr]">
      <section className="panel space-y-4">
        <label className="label">Start with
          <select className="field" value={seed?id(seed):''} onChange={e=>{select(e.target.value);choose('')}}>
            {pool.map(t=><option key={id(t)} value={id(t)}>{t.name} {ready(t)?'· '+t.bpm+' BPM · '+t.key:''}</option>)}
          </select></label>
        {seed && votes.filter(v=>v.good && songKey(v.a)===songKey(seed)).map(v=>
          <div key={pairKey(v.a,v.b)} className="text-accent">Previously mixed → <Song track={pool.find(t=>songKey(t)===songKey(v.b)) || v.b}/></div>)}
        <h2 className="text-xl font-bold">Try next</h2>
        <p className="text-sm text-muted">Compatible keys within 3% tempo, capped at 4 BPM after time adjustment. Artists from mixes you’ve saved get a small boost. These picks haven’t been checked by ear.</p>
        {!matches.length && <p>{!seed?'Add a playlist or load tracks in Studio.':!ready(seed)?'This track needs BPM and key for suggestions.':'No remaining tracks cleared the filters. Try another starting track.'}</p>}
        {matches.slice(0,5).map(t=><div key={id(t)} className="space-y-2 border-t border-line pt-4">
          <strong><Song track={t}/></strong>
          <div className="text-sm text-muted">{t.bpm} BPM · {t.key} · {t.timing} · {t.bpmDifference} BPM apart {t.familiar?'· Saved artist':''}</div>
          <div className="flex gap-2"><button className="btn" onClick={()=>rate(t,true)}>I’ve mixed these</button><button className="mini" onClick={()=>rate(t,false)}>Skip pair</button></div>
        </div>)}
        {seed && <div className="border-t border-line pt-4"><label className="label">Already mixed it with something else?
          <select className="field" value={second} onChange={e=>choose(e.target.value)}><option value="">Choose a second song</option>
          {pool.filter(t=>t!==seed).map(t=><option key={id(t)} value={id(t)}>{t.name}</option>)}</select></label>
          <button className="btn-primary mt-3" disabled={!partner} onClick={()=>rate(partner,true)}>Save mix</button></div>}
      </section>
      <aside className="space-y-4">
        <div className="panel space-y-3"><h2 className="font-bold">Add a favorite playlist</h2>
          <p className="text-sm text-muted">Connect Spotify in Studio first. Adding favorites here keeps your set and transitions intact.</p>
          <input className="field" aria-label="Spotify playlist" placeholder="Spotify playlist link" value={url} onChange={e=>setUrl(e.target.value)}/>
          <button className="btn-primary" disabled={busy||!url.trim()} onClick={add}>Add to My Music</button>
          <p role="status" className="text-sm">{message}</p>
        </div>
        <div className="panel space-y-2"><h2 className="font-bold">Blind test readiness</h2>
          <p className="text-sm text-muted">Spotify-only tracks still support metadata recommendations. Review possible local versions before rendering.</p>
          {playable.map(t=><p key={id(t)} className="text-sm text-accent">{t.name} <button className="mini" onClick={()=>onOpenAudio?.(t.audioResolution.audioId)}>Open</button></p>)}
          {review.map(t=><p key={id(t)} className="text-sm text-muted">{t.name} · {audioStatusLabel(t.audioResolution)} {t.audioResolution.status==='candidate'&&<button className="mini" onClick={()=>onOpenAudio?.(t.audioResolution.candidateAudioIds[0])}>Review version</button>}</p>)}
        </div>
        <div className="panel space-y-3"><h2 className="font-bold">Pair history · {votes.length}</h2>
          <details>
            <summary className="cursor-pointer text-sm text-accent">Import past mixes</summary>
            <p className="mt-2 text-sm text-muted">One mix per line, including songs outside your set. Imported mixes replace skips for the same direction.</p>
            <textarea className="field" rows={5} aria-label="Past mixes" placeholder="Title — Artist → Title — Artist" value={input} onChange={e=>setInput(e.target.value)}/>
            <button className="btn" disabled={!input.trim()} onClick={()=>{
              try {
                const next=importPairs(input,votes);
                if(save(next)){setInput('');say('Past mixes saved in this browser.')}
              } catch(e){say(e.message)}
            }}>Save past mixes</button>
          </details>
          {!votes.length && <p className="text-sm text-muted">Save a mix you like or skip a pairing to hide it in this direction.</p>}
          {votes.map(v=><div key={JSON.stringify([id(v.a),id(v.b)])} className="text-sm"><span className="text-accent">{v.good?'Mixed':'Skipped'}</span> {v.a.name} → {v.b.name} <button className="mini" onClick={()=>save(votes.filter(x=>x!==v))}>Undo</button></div>)}
        </div>
      </aside>
    </div>
  </main>
}
