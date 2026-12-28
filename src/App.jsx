import {useCallback,useEffect,useRef,useState} from 'react';
import {AudioLines,Upload,Plus,Shuffle,Sparkles,Copy,Download,Trash2,ArrowUp,ArrowDown,Radio,ExternalLink} from 'lucide-react';
import {catalog,colors,defaults,validate,parseBulk,reorder} from './services/mixEngine.js';
import * as spotify from './services/spotify.js';
import {enrichTracks} from './services/archive.js';
import * as localCatalog from './services/localCatalog.js';
import MyMusic from './MyMusic.jsx';
import Discover from './Discover.jsx';
import AudioLab from './AudioLab.jsx';
import {audioStatusLabel,mergeMetadata,applyAudioResolution} from './services/recordingIdentity.js';

import {withEntryIds,pairKey,pairsFor,restoreSet,retainPlans,generateMissing,pairFingerprint,currentValidation} from './services/transitionQueue.js';

function readSaved(){try{const value=JSON.parse(localStorage.getItem('mixlab'));if(value&&Array.isArray(value.tracks))return restoreSet(value);}catch{}return {tracks:[],plans:{}};}
function Waveform({category,preset,length}){
  const ref=useRef(null);
  useEffect(()=>{
    const c=ref.current,ctx=c.getContext('2d'),w=c.width,h=c.height;
    ctx.fillStyle='#101712';ctx.fillRect(0,0,w,h);
    for(let i=0;i<=32;i++){ctx.strokeStyle=i%4?'#263129':'#405043';ctx.beginPath();ctx.moveTo(i*w/32,0);ctx.lineTo(i*w/32,h);ctx.stroke();}
    for(let deck=0;deck<2;deck++){
      const y=66+deck*130;
      for(let i=0;i<w;i+=3){
        const v=7+Math.abs(Math.sin(i*1.7+deck)*Math.cos(i*.024))*45;
        ctx.strokeStyle='#3761aa';ctx.beginPath();ctx.moveTo(i,y-v);ctx.lineTo(i,y+v);ctx.stroke();
        ctx.strokeStyle='#bd8647';ctx.beginPath();ctx.moveTo(i,y-v*.62);ctx.lineTo(i,y+v*.62);ctx.stroke();
      }
      ctx.strokeStyle=colors[category];ctx.lineWidth=3;
      if((category==='Volume'&&preset!=='Custom')||(category==='EQ'&&preset!=='None')){
        ctx.beginPath();
        for(let i=0;i<=w;i++){
          const t=i/w;let v=deck?t:1-t;
          if(category==='Volume'){
            if(preset==='Smooth crossfade')v=deck?Math.sin(t*Math.PI/2):Math.cos(t*Math.PI/2);
            if(preset==='Overlap')v=1;
            if(preset==='Center cut')v=deck?Number(t>=.5):Number(t<.5);
            if(preset==='Cut in fade out')v=deck?1:1-t;
            if(preset==='Fade in cut out')v=deck?t:Number(t<1);
            if(preset==='Fade in fast out')v=deck?t:Math.min(1,(1-t)*4);
            if(preset==='Fade in 1 bar cut out')v=deck?Math.min(1,t*Number(length)/4):Number(t<1);
            if(preset==='Overlap 1 bar cut out')v=deck?Number(t>=1-4/Number(length)):Number(t<1);
          }else{
            const center=preset==='Start bass swap'?.1:preset==='End bass swap'?.9:.5;
            const f=preset.includes('swap')?Math.max(0,Math.min(1,(t-center)*30+.5)):preset==='Quick bass cut'?Math.min(1,t*8):preset==='Long bass cut'?Math.min(1,t*2):t;
            v=deck?f:1-f;
          }
          if(i===0)ctx.moveTo(i,y+50-v*100);else ctx.lineTo(i,y+50-v*100);
        }
        ctx.stroke();
      }else if(category==='Looping'&&preset!=='None'&&deck===0){
        const step=w*parseInt(preset,10)/Number(length);
        for(let x=0;x<w;x+=step){ctx.fillStyle='#ffa50022';ctx.fillRect(x,5,Math.min(step,w-x),120);ctx.strokeRect(x,5,Math.min(step,w-x),120);}
      }else if(category==='Filter'&&preset!=='None'){
        const lower=preset.toLowerCase(),active=deck?lower.includes('filter in'):lower.includes('filter out')||lower.includes('half out');
        const high=deck?lower.includes('high pass filter in'):lower.includes('high pass filter out')||lower.includes('high-pass');
        ctx.beginPath();ctx.moveTo(0,y+(active&&deck?(high?-45:45):0));ctx.lineTo(w,y+(active&&!deck?(high?-45:45):0));ctx.stroke();
      }else if(category==='Effects'&&preset!=='None'&&deck===0){
        const x=preset.includes('center')?w*.45:w*.85;ctx.fillStyle='#ffffff26';ctx.fillRect(x,5,w*.15,120);ctx.fillStyle='#fff';ctx.fillText('FX',x+8,20);
      }
    }
    ctx.lineWidth=1;
  },[category,preset,length]);
  return <canvas ref={ref} width={900} height={260} role="img" aria-label="Illustrative waveform preview" className="h-[220px] w-full rounded-xl border border-line bg-night"/>;
}
async function analyzeFile(file){
  const context=new AudioContext();
  try{
    const buffer=await context.decodeAudioData(await file.arrayBuffer()),samples=buffer.getChannelData(0),hop=Math.max(1,Math.round(buffer.sampleRate*.01)),env=[];
    let prev=0;const limit=Math.min(samples.length,buffer.sampleRate*120);
    for(let i=0;i<limit;i+=hop){let sum=0,count=0;for(let j=i;j<Math.min(i+hop,limit);j+=4){sum+=samples[j]**2;count++;}const energy=Math.sqrt(sum/Math.max(1,count));env.push(Math.max(0,energy-prev));prev=energy;}
    let best=0,lag=0;
    for(let k=30;k<=100;k++){let score=0;for(let i=k;i<env.length;i++)score+=env[i]*env[i-k];score/=Math.max(1,env.length-k);if(score>best){best=score;lag=k;}}
    return {name:file.name,bpm:lag?Math.round(6000/lag):0,key:'',duration:buffer.duration,source:'Local audio · approximate BPM'};
  }finally{await context.close();}
}
export default function App(){
  const [page,setPage]=useState('Studio');
  const [selectedAudio,setSelectedAudio]=useState('');
  const [handoff,setHandoff]=useState(null);
  function openAudio(audioId){setHandoff(null);setSelectedAudio(audioId);setPage('Audio Lab');}
  function openTransition(row){setSelectedAudio(row.outgoing.audioId);setHandoff(row);setPage('Audio Lab');}
  const [catalogStatus,setCatalogStatus]=useState('checking');

  useEffect(()=>{
    let active=true;
    async function check(){
      try{
        const result=await localCatalog.health();
        if(active)setCatalogStatus(
          result.status==='ready'?'ready':'offline'
        );
      }catch{
        if(active)setCatalogStatus('offline');
      }
    }
    check();
    const timer=setInterval(check,15000);
    return ()=>{active=false;clearInterval(timer);};
  },[]);
  const [saved]=useState(readSaved),[tracks,setTracks]=useState(saved.tracks),[plans,setPlans]=useState(saved.plans),[pair,setPair]=useState(0),[tab,setTab]=useState('Volume');
  const [style,setStyle]=useState('Seamless'),[name,setName]=useState(''),[bpm,setBpm]=useState(''),[key,setKey]=useState(''),[bulk,setBulk]=useState('');
  const [playlist,setPlaylist]=useState(''),[client,setClient]=useState(spotify.clientId),[isConnected,setConnected]=useState(spotify.connected),[busy,setBusy]=useState(false),[notice,setNotice]=useState('');
  const [metadataBusy,setMetadataBusy]=useState(false);
  const [metadataProgress,setMetadataProgress]=useState('');
  const priorityRef=useRef([]);
  const files=useRef(null),callbackRan=useRef(false),notify=useCallback(text=>setNotice(text),[]);
  const activePair=Math.min(pair,Math.max(0,tracks.length-2));
  useEffect(()=>{
    priorityRef.current=[
      tracks[activePair]?.spotifyId,
      tracks[activePair+1]?.spotifyId
    ].filter(Boolean);
  },[tracks,activePair]);
  const queue=pairsFor(tracks);
  const activeKey=pairKey(tracks[activePair],tracks[activePair+1]);
  const plan={...defaults(),...(plans[activeKey]||{})};
  const [validations,setValidations]=useState({});
  const [validating,setValidating]=useState(false);
  const [validationError,setValidationError]=useState('');
  const activeValidation=currentValidation(queue[activePair],validations);
  const checked=queue.map(p=>currentValidation(p,validations));
  async function validateQueue(pairs){
    if(validating||!pairs.length)return;
    setValidating(true);setValidationError('');
    // Clear old results for requested pairs; a partially failed batch must not look current.
    setValidations(old=>Object.fromEntries(Object.entries(old).filter(([id])=>!pairs.some(p=>p.pairId===id))));
    try{
      await localCatalog.validateTransitions(pairs,undefined,(batch,results)=>{
        setValidations(old=>({...old,...Object.fromEntries(batch.map((p,i)=>[
          p.pairId,{fingerprint:pairFingerprint(p),result:results[i]}
        ]))}));
      });
    }catch(e){setValidationError(e.message);}
    finally{setValidating(false);}
  }
  useEffect(()=>{try{localStorage.setItem('mixlab',JSON.stringify({tracks,plans}));}catch(e){console.warn('Local save failed',e);}},[tracks,plans]);
  useEffect(()=>{if(callbackRan.current)return;callbackRan.current=true;spotify.callback().then(ok=>{if(ok){setConnected(true);notify('Spotify connected. Paste a playlist URL.');}}).catch(e=>notify(e.message));},[notify]);
  function replace(next){const assigned=withEntryIds(next);setTracks(assigned);setPlans(old=>retainPlans(assigned,old));setPair(0);}
  function add(next){setTracks(old=>[...old,...withEntryIds(next,old)]);}

  function addDiscovered(track){
    setTracks(old=>old.some(t=>t.spotifyId===track.spotifyId)
      ?old:[...old,...withEntryIds([track],old)]);
    notify('Added '+track.title+' to your set.');
  }
  function changePlan(patch){if(activeKey)setPlans(old=>({...old,[activeKey]:{...defaults(),...(old[activeKey]||{}),...patch}}));}
  function manual(){try{add([validate({name,bpm,key})]);setName('');setBpm('');setKey('');notify('Track added.');}catch(e){notify(e.message);}}
  function bulkImport(){try{const next=parseBulk(bulk);if(!next.length)throw Error('Paste tracks first.');add(next);setBulk('');notify('Imported '+next.length+' tracks.');}catch(e){notify(e.message);}}
  function edit(i){const t=tracks[i],tempo=prompt('BPM (blank for unknown)',t.bpm||'');if(tempo===null)return;const camelot=prompt('Camelot key (blank for unknown)',t.key||'');if(camelot===null)return;try{const next=[...tracks];next[i]=validate({...t,bpm:tempo,key:camelot,source:'Manually edited'});replace(next);}catch(e){notify(e.message);}}
  function move(i,delta){const j=i+delta;if(j<0||j>=tracks.length)return;const next=[...tracks];[next[i],next[j]]=[next[j],next[i]];replace(next);}
  function saveExport(){if(tracks.length<2)return;const data=tracks.slice(0,-1).map((t,i)=>({from:t.name,to:tracks[i+1].name,...defaults(),...(plans[pairKey(t,tracks[i+1])]||{})})),url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download='mixlab-plan.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1500);}
  async function copy(){if(tracks.length<2)return notify('Add two tracks first.');const data={from:tracks[activePair].name,to:tracks[activePair+1].name,...plan};try{await navigator.clipboard.writeText(JSON.stringify(data,null,2));notify('Transition settings copied.');}catch{notify('Clipboard unavailable — use Export.');}}
  async function enrich(){
    if(metadataBusy)return;
    setMetadataBusy(true);
    setMetadataProgress('Starting lookup...');
    try{
      let working=tracks;
      let localUpdated=0;
      try{
        setMetadataProgress('Searching local catalog...');
        const local=await localCatalog.enrichAndResolve(tracks);
        working=local.tracks;
        localUpdated=local.updated;
        const found=new Map(working.filter(t=>t.spotifyId).map(t=>[t.spotifyId,t]));
        const byOriginal=new Map(tracks.map((t,i)=>[t,working[i]]));
        setTracks(old=>old.map(t=>{
          const f=t.spotifyId?found.get(t.spotifyId):byOriginal.get(t);
          if(!f)return t;
          return applyAudioResolution(f.catalogMatch?mergeMetadata(t,f):t,f.audioResolution);
        }));
      }catch{
        setMetadataProgress('Local catalog unavailable. Using archive...');
      }

      if(!working.some(t=>t.spotifyId&&(!t.bpm||!t.key))){
        setMetadataProgress('Lookup finished');
        notify('Updated '+localUpdated+' tracks from catalog or local audio.');
        return;
      }

      const result=await enrichTracks(
        working,
        (n,total)=>setMetadataProgress(
          'Background lookup: '+n+'/'+total
        ),
        f=>setTracks(old=>old.map(t=>
          t.spotifyId===f.spotifyId
          ?{...t,bpm:t.bpm||f.bpm,
            key:t.key||f.key,
            source:(!t.bpm&&f.bpm)||(!t.key&&f.key)
              ?f.source:t.source}
          :t
        )),
        ()=>priorityRef.current
      );
      setMetadataProgress('Lookup finished');
      notify('Updated '+(localUpdated+result.updated)+' tracks. '+result.warning);
    }catch(e){
      setMetadataProgress('Lookup stopped');
      notify(e.message);
    }finally{
      setMetadataBusy(false);
    }
  }
  async function doImport(){setBusy(true);try{const next=await spotify.importPlaylist(playlist,n=>notify('Loading Spotify playlist: '+n+' tracks...'));if(tracks.length&&!confirm('Replace your current set with '+next.length+' Spotify tracks?'))return;let imported=next;
      let updated=0;
      try{
        const result=await localCatalog.enrichAndResolve(next);
        imported=result.tracks;
        updated=result.updated;
      }catch{}
      replace(imported);
      notify('Imported '+next.length+' Spotify tracks. '+updated+' enriched locally.');}catch(e){notify(e.message);}finally{setBusy(false);}}
  async function doAudio(){const selected=Array.from(files.current?.files||[]);if(!selected.length)return notify('Choose audio files first.');setBusy(true);try{const next=[];let failures=0;for(const file of selected){try{notify('Analyzing '+file.name+'...');next.push(await analyzeFile(file));}catch(e){console.error(e);failures++;}}if(next.length)add(next);notify('Added '+next.length+' audio tracks. '+failures+' failed. BPM estimates need verification.');files.current.value='';}finally{setBusy(false);}}
  const fmt=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0');
  return <div className="min-h-screen">
    <header className="border-b border-line bg-[#111713]"><div className="mx-auto flex max-w-[1500px] items-center justify-between px-5 py-5">
      <div className="flex items-center gap-3"><span className="grid h-11 w-11 place-items-center rounded-xl bg-accent text-night"><AudioLines size={24}/></span><span className="text-3xl font-extrabold tracking-tighter">mixlab<span className="text-accent">.</span></span></div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {['Studio','My Music','Discover','Audio Lab'].map(item=>
          <button key={item}
            className={page===item?'btn-primary':'btn'}
            onClick={()=>setPage(item)}>{item}</button>
        )}
        <span className={'text-xs '+(catalogStatus==='ready'?'text-accent':'text-muted')}>
          ● Catalog {catalogStatus}
        </span>
      </div>
    </div></header>
    {page==='My Music' ? <MyMusic tracks={tracks} onOpenAudio={openAudio}/> : page==='Audio Lab'
      ? <AudioLab initialAudioId={selectedAudio} initialTransition={handoff}/>
      : page==='Discover'
      ? <Discover tracks={tracks} onAdd={addDiscovered}/>
      : <main className="mx-auto grid max-w-[1500px] gap-6 px-4 py-7 sm:px-6 lg:grid-cols-[380px_minmax(0,1fr)]">
    <aside className="space-y-5">
      <section className="panel"><div className="mb-5 flex items-center justify-between"><h2 className="text-lg font-bold">Your set</h2><span className="text-xs text-muted">{tracks.length} tracks</span></div>
        <label className="label">Spotify playlist URL</label><input className="field" placeholder="https://open.spotify.com/playlist/…" value={playlist} onChange={e=>setPlaylist(e.target.value)}/>
        <label className="label mt-3">Spotify developer client ID</label><input className="field" placeholder="32-character Client ID" value={client} onChange={e=>setClient(e.target.value)}/>
        <div className="mt-3 grid grid-cols-2 gap-2"><button className="btn" disabled={busy} onClick={async()=>{if(isConnected){spotify.disconnect();setConnected(false);notify('Spotify disconnected.');}else try{await spotify.connect(client);}catch(e){notify(e.message);}}}><Radio size={15}/>{isConnected?'Disconnect':'Connect Spotify'}</button><button className="btn-primary" disabled={busy||!isConnected} onClick={doImport}><Upload size={15}/> Import</button></div>
        <p className="mt-2 text-[11px] leading-5 text-muted">{isConnected?'● Spotify connected':'Spotify PKCE redirect: '+location.origin+'/'}</p>
        <div className="mt-4 rounded-xl border border-line p-3"><div className="text-xs font-semibold">Metadata coverage</div><p className="mt-2 text-xs text-muted">{tracks.filter(t=>t.bpm>0).length}/{tracks.length} BPM · {tracks.filter(t=>t.key).length}/{tracks.length} key</p><button className="btn mt-3 w-full" disabled={busy||metadataBusy||!tracks.length} onClick={enrich}><Sparkles size={15}/> {metadataBusy?'Looking up metadata…':'Refresh metadata & local audio'}</button>
    {metadataProgress&&<p className="mt-2 text-xs text-accent">{metadataProgress}</p>}<p className="mt-2 text-[11px] text-muted">Background metadata lookup. Keep mixing while it runs.</p></div>
        <div className="my-5 border-t border-line"/>
        <label className="label">Bulk import · Song | BPM | Key</label><textarea className="field" rows={3} placeholder={'Track — artist | 124 | 8A\nAnother — artist | 126 | 9A'} value={bulk} onChange={e=>setBulk(e.target.value)}/><button className="btn mt-2 w-full" onClick={bulkImport}>Import track list</button>
        <div className="my-5 border-t border-line"/>
        <label className="label">Analyze local audio files</label><input className="field text-xs" type="file" accept="audio/*" multiple ref={files}/><button className="btn mt-2 w-full" disabled={busy} onClick={doAudio}>Analyze and add files</button>
        <div className="my-5 border-t border-line"/>
        <label className="label">Add a track</label><input className="field" placeholder="Song — artist" value={name} onChange={e=>setName(e.target.value)}/><div className="grid grid-cols-2 gap-2"><input className="field" type="number" min="1" max="300" placeholder="BPM" value={bpm} onChange={e=>setBpm(e.target.value)}/><input className="field" placeholder="Camelot key" value={key} onChange={e=>setKey(e.target.value)}/></div><button className="btn-primary mt-2 w-full" onClick={manual}><Plus size={15}/> Add track</button>
        <div className="mt-5 space-y-2">{tracks.map((t,i)=><div key={t.entryId} className="flex items-center gap-2 rounded-xl border border-line bg-[#202722] p-2.5">
          {t.cover?<img src={t.cover} alt="" className="h-10 w-10 rounded-lg object-cover"/>:<div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[#304033] text-xs text-accent">{i+1}</div>}
          <div className="min-w-0 flex-1"><div className="truncate text-xs font-semibold" title={t.name}>{t.name}</div><div className="mt-1 text-[11px] text-muted">{t.bpm||'?'} BPM · {t.key||'Key unknown'} {t.duration?' · '+fmt(t.duration):''}</div><div className="text-[10px] text-muted">{t.source}{t.metadataProvenance?.bpm&&<span> · BPM: {t.metadataProvenance.bpm}</span>}</div>{t.audioResolution&&<div className="text-[10px] text-muted">{audioStatusLabel(t.audioResolution)} {t.audioResolution.status==='linked'&&<button className="text-accent" onClick={()=>openAudio(t.audioResolution.audioId)}>Open in Audio Lab</button>}</div>}{t.url?.startsWith('https://open.spotify.com/track/')&&<a href={t.url} target="_blank" rel="noopener noreferrer" className="mt-1 flex items-center gap-1 text-[11px] text-accent">Spotify <ExternalLink size={10}/></a>}</div>
          <button className="mini" title="Edit" onClick={()=>edit(i)}>Edit</button><button className="mini" title="Move up" disabled={!i} onClick={()=>move(i,-1)}><ArrowUp size={13}/></button><button className="mini" title="Move down" disabled={i===tracks.length-1} onClick={()=>move(i,1)}><ArrowDown size={13}/></button><button className="mini" title="Remove" onClick={()=>replace(tracks.filter((_,j)=>i!==j))}><Trash2 size={13}/></button>
        </div>)}{!tracks.length&&<p className="rounded-xl border border-dashed border-line py-6 text-center text-xs text-muted">Your set is empty. Import songs to start.</p>}</div>
      </section>
      <section className="panel"><h2 className="mb-4 text-lg font-bold">Mix style</h2><select className="field" value={style} onChange={e=>setStyle(e.target.value)}>{['Seamless','Club DJ','Late night','Festival'].map(s=><option key={s}>{s}</option>)}</select>
        <button disabled={tracks.length<2} className="btn-primary mt-3 w-full" onClick={()=>{setPlans(old=>generateMissing(tracks,style,old));notify('Filled missing recommendations; existing settings preserved.');}}><Sparkles size={15}/> Recommend transitions</button>
        <button disabled={tracks.length<2} className="btn mt-2 w-full" onClick={()=>{if(!confirm('Reorder songs? Settings for surviving adjacent pairs are kept.'))return;const next=reorder(tracks);setTracks(next);setPlans(old=>generateMissing(next,style,old));setPair(0);notify('Set reordered.');}}><Shuffle size={15}/> Smart reorder + generate</button><p className="mt-3 text-[11px] text-muted">Saved locally to this browser.</p>
      </section>
    </aside>
    <article className="space-y-5">
      <div><div className="mb-2 text-xs font-bold uppercase tracking-[.2em] text-accent">DJ workspace</div><h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">Transition studio<span className="text-accent">.</span></h1><p className="mt-2 text-sm text-muted">Build a mix, one transition at a time.</p></div>
      <section className="panel space-y-4">
        <div className="grid grid-cols-2 gap-4"><div><div className="label">Outgoing · Deck A</div><div className="mt-2 break-words font-semibold">{tracks[activePair]?.name||'Add a track'}</div><p className="mt-1 text-xs text-muted">{tracks[activePair]?.bpm||'?'} BPM · {tracks[activePair]?.key||'Unknown key'}</p></div><div className="text-right"><div className="label">Incoming · Deck B</div><div className="mt-2 break-words font-semibold">{tracks[activePair+1]?.name||'Add another track'}</div><p className="mt-1 text-xs text-muted">{tracks[activePair+1]?.bpm||'?'} BPM · {tracks[activePair+1]?.key||'Unknown key'}</p></div></div>
        <Waveform category={tab} preset={plan[tab]} length={plan.length}/><p className="text-[11px] text-muted">Illustrative waveforms and approximate preset curves — no Spotify audio playback.</p>
        <label className="label">Transition pair</label><select className="field" disabled={tracks.length<2} value={activePair} onChange={e=>setPair(Number(e.target.value))}>{tracks.slice(0,-1).map((t,i)=><option key={i} value={i}>{i+1}. {t.name} → {tracks[i+1].name}</option>)}{tracks.length<2&&<option>No transitions yet</option>}</select>
        <div className="grid gap-3 sm:grid-cols-3"><div><label className="label">Length · beats</label><select className="field" value={plan.length} onChange={e=>changePlan({length:e.target.value})}>{['8','16','32','64'].map(x=><option key={x}>{x}</option>)}</select></div><div><label className="label">Outgoing cue</label><input className="field" placeholder="mm:ss" value={plan.out} onChange={e=>changePlan({out:e.target.value})}/></div><div><label className="label">Incoming cue</label><input className="field" placeholder="mm:ss" value={plan.in} onChange={e=>changePlan({in:e.target.value})}/></div></div>
      </section>
      <section className="panel space-y-3">
        <h2 className="text-lg font-bold">Local transition queue</h2>
        <p className="text-xs text-muted">Check exact local recordings and detected beat timing. Spotify settings remain separate; loops, effects and manual cues are not copied to the local renderer.</p>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" disabled={validating||!activeKey} onClick={()=>validateQueue([queue[activePair]])}>Validate pair</button>
          <button className="btn" disabled={validating||!queue.length} onClick={()=>validateQueue(queue)}>Validate all</button>
        </div>
        <p role="status" className="text-xs text-muted">{validating?'Checking local recordings…':checked.filter(Boolean).length+'/'+queue.length+' checked · '+checked.filter(r=>r?.status==='plan_available').length+' timing plans available'}</p>
        {validationError&&<p role="alert" className="text-sm text-red-300">{validationError}</p>}
        <div className="max-h-56 overflow-y-auto space-y-1">
          {queue.map((p,i)=><button key={p.pairId} className={'w-full rounded-lg border p-2 text-left text-xs '+(i===activePair?'border-accent':'border-line')} onClick={()=>setPair(i)}>
            <span className="block truncate">{tracks[i].name} → {tracks[i+1].name}</span>
            <span className="text-muted">{({plan_available:'Timing plan available',review_required:'Recording needs review',metadata_only:'Metadata only',incompatible:'Timing incompatible',unavailable:'Local audio unavailable'})[checked[i]?.status]||'Not checked'}</span>
          </button>)}
        </div>
        {activeValidation&&<div className="rounded-lg border border-line p-3 space-y-2">
          <p className="text-sm">{activeValidation.reason}</p>
          {activeValidation.cue&&<>
            <p className="text-xs text-muted">A {activeValidation.cue.startA.toFixed(2)}s · B {activeValidation.cue.startB.toFixed(2)}s · {activeValidation.cue.duration.toFixed(2)}s overlap · {activeValidation.cue.approved?'Prior listener-approved cues':'Estimated beat-grid cues'} · Not rendered</p>
            <button className="btn-primary" onClick={()=>openTransition(activeValidation)}>Open validated pair in Audio Lab</button>
          </>}
        </div>}
      </section>
      <section className="panel"><h2 className="mb-5 text-lg font-bold">Spotify settings</h2><div className="mb-5 flex flex-wrap gap-2">{Object.keys(catalog).map(k=><button key={k} className="btn" style={{color:colors[k],borderColor:k===tab?colors[k]:undefined}} onClick={()=>setTab(k)}>{k}</button>)}</div>
        <div className="grid gap-2 sm:grid-cols-2">{catalog[tab].map(v=><button key={v} onClick={()=>changePlan({[tab]:v})} className={'rounded-xl border px-3 py-3 text-left text-xs font-semibold transition hover:border-accent '+(plan[tab]===v?'border-accent bg-[#203a29] text-white':'border-line bg-[#202721] text-[#b1bdb4]')}>{plan[tab]===v?'✓  ':''}{v}</button>)}</div>
        <button className="btn mt-5 w-full" onClick={copy}><Copy size={15}/> Copy transition settings</button>
      </section>
      <section className="panel"><h2 className="mb-3 text-lg font-bold">Mix intelligence</h2><p className="text-sm leading-7 text-[#c0cec3]">{tracks.length>=2?plan.reason:'Add two tracks to get a starting recommendation.'}</p><p className="mt-3 text-xs text-muted">Recommendations are heuristic, not audio analysis. Verify the transitions by listening in Spotify.</p><button disabled={tracks.length<2} className="btn mt-5" onClick={saveExport}><Download size={15}/> Export mix plan</button></section>
    </article></main>}<footer className="mx-auto max-w-7xl px-5 py-6 text-center text-xs text-muted">BPM and key metadata provider: <a className="underline text-accent" href="https://getsongbpm.com/" target="_blank" rel="noopener noreferrer">GetSongBPM</a> (integration pending).</footer>
    {notice&&<div role="status" aria-live="polite" className="fixed bottom-5 right-5 z-50 max-w-sm rounded-xl border border-[#457c52] bg-[#1b3927] px-4 py-3 text-sm text-white shadow-xl"><button className="float-right ml-4" onClick={()=>setNotice('')}>×</button>{notice}</div>}
  </div>;
}