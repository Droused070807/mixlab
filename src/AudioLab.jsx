import {jobHealth,scanLibrary} from './services/audioJobs.js';
import AdvancedPreview from './AdvancedPreview.jsx';
import PairPicker from './PairPicker.jsx';
import TransitionPreview from './TransitionPreview.jsx';
import {useEffect,useRef,useState} from 'react';
import {
  AudioLines,Play,Pause,SkipBack,Volume2,
  Disc3,ZoomIn,ZoomOut,RefreshCw,Flag
} from 'lucide-react';

const BASE='/catalog-api/api/audio';

function formatTime(value){
  const t=Math.max(0,Number(value)||0);
  return `${Math.floor(t/60)}:${String(Math.floor(t%60)).padStart(2,'0')}`;
}

async function request(path,signal){
  const response=await fetch(BASE+path,{signal});
  if(!response.ok)throw new Error(`Audio API: ${response.status}`);
  return response.json();
}

function Waveform({analysis,time,zoom,color,onSeek,cue}){
  const canvas=useRef(null);
  const [size,setSize]=useState(0);

  useEffect(()=>{
    const element=canvas.current;
    const observer=new ResizeObserver(()=>setSize(element.clientWidth));
    observer.observe(element);
    return ()=>observer.disconnect();
  },[]);

  const duration=analysis?.duration||1;
  const visible=duration/zoom;
  const start=Math.max(0,Math.min(duration-visible,time-visible/2));

  useEffect(()=>{
    const c=canvas.current;
    if(!c)return;

    const dpr=window.devicePixelRatio||1;
    const w=c.clientWidth||800;
    const h=c.clientHeight||140;

    c.width=w*dpr;
    c.height=h*dpr;

    const ctx=c.getContext('2d');
    ctx.scale(dpr,dpr);

    ctx.fillStyle='#0d120f';
    ctx.fillRect(0,0,w,h);

    if(!analysis)return;

    const xFor=t=>(t-start)/visible*w;

    const {min,max,startSeconds}=analysis.waveform;

    ctx.strokeStyle='#29352d';
    ctx.beginPath();
    ctx.moveTo(0,h/2);
    ctx.lineTo(w,h/2);
    ctx.stroke();

    ctx.strokeStyle=color;
    ctx.lineWidth=Math.max(1,w/min.length*zoom);

    ctx.beginPath();

    for(let i=0;i<min.length;i++){
      const x=xFor(startSeconds[i]);

      if(x<0||x>w)continue;

      ctx.moveTo(x,h/2-max[i]*h*.46);
      ctx.lineTo(x,h/2-min[i]*h*.46);
    }

    ctx.stroke();

    // These are detected beats, not verified downbeats.
    ctx.strokeStyle='#ffffff20';
    ctx.lineWidth=1;
    ctx.beginPath();

    for(const beat of analysis.beats){
      const x=xFor(beat);
      if(x<0||x>w)continue;
      ctx.moveTo(x,0);
      ctx.lineTo(x,h);
    }

    ctx.stroke();

    if(cue!==null){
      const x=xFor(cue);
      if(x>=0&&x<=w){
        ctx.strokeStyle='#fbbf24';
        ctx.lineWidth=2;
        ctx.beginPath();
        ctx.moveTo(x,0);
        ctx.lineTo(x,h);
        ctx.stroke();
      }
    }

    const played=Math.max(0,Math.min(w,xFor(time)));

    ctx.fillStyle='#ffffff09';
    ctx.fillRect(0,0,played,h);

    ctx.strokeStyle='#ffffff';
    ctx.lineWidth=2;
    ctx.beginPath();
    ctx.moveTo(played,0);
    ctx.lineTo(played,h);
    ctx.stroke();

  },[analysis,time,zoom,color,size,start,visible,cue]);

  return (
    <div>
      <canvas
        ref={canvas}
        role="img"
        aria-label="Measured audio waveform with detected beat markers"
        className="h-[140px] w-full cursor-crosshair rounded-lg border border-line"
        onClick={event=>{
          if(!analysis)return;
          const r=event.currentTarget.getBoundingClientRect();
          const fraction=(event.clientX-r.left)/r.width;
          onSeek(start+fraction*visible);
        }}
      />
      <div className="mt-2 flex justify-between text-xs text-muted">
        <span>{formatTime(start)}</span>
        <span>{formatTime(start+visible)}</span>
      </div>
    </div>
  );
}

function Deck({label,tracks,id,onSelect,color,mixGain,plannedCue=null}){
  const audio=useRef(null);
  const [analysis,setAnalysis]=useState(null);
  const [playing,setPlaying]=useState(false);
  const [time,setTime]=useState(0);
  const [volume,setVolume]=useState(.75);
  const [zoom,setZoom]=useState(1);
  const [cue,setCue]=useState(null);
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(false);

  const track=tracks.find(t=>t.audioId===id);

  useEffect(()=>{
    const controller=new AbortController();

    setAnalysis(null);
    setTime(0);
    setPlaying(false);
    setCue(null);
    setZoom(1);
    setError('');
    setLoading(Boolean(id));

    if(id){
      request(`/analysis/${id}`,controller.signal)
        .then(data=>{
          if(!controller.signal.aborted){
            setAnalysis(data);
            setLoading(false);
          }
        })
        .catch(e=>{
          if(!controller.signal.aborted){
            setError(e.message);
            setLoading(false);
          }
        });
    }

    return ()=>controller.abort();
  },[id]);

  useEffect(()=>{setCue(plannedCue);},[id,plannedCue]);

  useEffect(()=>{
    if(audio.current){
      audio.current.volume=Math.max(
        0,Math.min(1,volume*mixGain)
      );
    }
  },[volume,mixGain,id]);

  useEffect(()=>{
    if(!playing)return;

    let frame;

    function update(){
      if(audio.current)setTime(audio.current.currentTime);
      frame=requestAnimationFrame(update);
    }

    frame=requestAnimationFrame(update);
    return ()=>cancelAnimationFrame(frame);
  },[playing]);

  function seek(t){
    const element=audio.current;

    if(!element||!Number.isFinite(element.duration))return;

    const next=Math.max(0,Math.min(element.duration,t));

    element.currentTime=next;
    setTime(next);
  }

  async function toggle(){
    const element=audio.current;
    if(!element)return;

    try{
      if(element.paused)await element.play();
      else element.pause();
    }catch(e){
      setError(e.message);
    }
  }

  const duration=analysis?.duration||track?.duration||0;

  return (
    <section className="min-w-0 space-y-4 rounded-2xl border border-line bg-panel p-5">

      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Disc3 size={19} style={{color}}/>
          <span className="text-xs font-bold tracking-widest" style={{color}}>
            DECK {label}
          </span>
        </div>
        <span className="text-xs text-muted">LOCAL AUDIO</span>
      </div>

      <select
        value={id}
        onChange={e=>onSelect(e.target.value)}
        className="w-full rounded-lg border border-line bg-night p-3 text-sm text-white"
      >
        <option value="">Select a track</option>
        {tracks.map(t=>(
          <option key={t.audioId} value={t.audioId}>
            {t.title} — {t.artist}
          </option>
        ))}
      </select>

      <div className="flex items-center gap-4">
        <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-xl bg-night">
          <Disc3 size={36} style={{color}}/>
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="break-words text-lg font-bold">
            {track?.title||'No track selected'}
          </h3>
          <p className="text-sm text-muted">{track?.artist}</p>
          {track?.credit && <p className="text-xs text-muted">
            <a className="underline" href={track.credit.page} target="_blank" rel="noreferrer">Source · {track.credit.artist}</a>
            {' / '}
            <a className="underline" href={track.credit.license} target="_blank" rel="noreferrer">CC BY</a>
          </p>}
        </div>
        <div className="text-right">
          <div className="text-2xl font-bold tabular-nums" style={{color}}>
            {track?.tempo?.spanBpm?.toFixed(2)||'—'}
          </div>
          <div className="text-xs text-muted">Span BPM</div>
        </div>
      </div>

      {id&&(
        <audio
          key={id}
          ref={audio}
          src={`${BASE}/stream/${id}`}
          preload="metadata"
          onPlay={()=>setPlaying(true)}
          onPause={()=>setPlaying(false)}
          onEnded={()=>setPlaying(false)}
          onTimeUpdate={e=>setTime(e.currentTarget.currentTime)}
          onError={()=>setError('Unable to play local audio')}
        />
      )}

      {loading&&<p className="text-sm text-muted">Loading analysis…</p>}
      {error&&<p className="text-sm text-red-400">{error}</p>}

      <Waveform
        analysis={analysis}
        time={time}
        zoom={zoom}
        color={color}
        onSeek={seek}
        cue={cue}
      />

      <div className="flex items-center justify-between gap-3">
        <div className="font-mono text-lg tabular-nums">
          {formatTime(time)}
          <span className="text-sm text-muted"> / {formatTime(duration)}</span>
        </div>

        <div className="flex items-center gap-2">
          <button
            aria-label="Zoom out"
            className="btn"
            onClick={()=>setZoom(z=>Math.max(1,z/2))}
          ><ZoomOut size={16}/></button>
          <span className="text-xs text-muted">{zoom}×</span>
          <button
            aria-label="Zoom in"
            className="btn"
            onClick={()=>setZoom(z=>Math.min(32,z*2))}
          ><ZoomIn size={16}/></button>
        </div>
      </div>

      <input
        aria-label={`Deck ${label} playback position`}
        type="range"
        min="0"
        max={duration||1}
        step=".01"
        value={Math.min(time,duration||1)}
        disabled={!id}
        onChange={e=>seek(Number(e.target.value))}
        className="w-full"
        style={{accentColor:color}}
      />

      <div className="flex flex-wrap items-center gap-3">
        <button
          className="btn"
          aria-label="Return to start"
          disabled={!id}
          onClick={()=>seek(0)}
        ><SkipBack size={18}/></button>

        <button
          disabled={!id}
          aria-label={playing?'Pause':'Play'}
          onClick={toggle}
          style={{backgroundColor:color}}
          className="flex h-12 w-12 items-center justify-center rounded-full text-black disabled:opacity-40"
        >
          {playing?<Pause size={22}/>:<Play size={22}/>}
        </button>

        <button
          disabled={!id}
          className="btn flex items-center gap-2"
          onClick={()=>setCue(time)}
        ><Flag size={15}/> Set cue</button>

        <button
          disabled={cue===null}
          className="btn"
          onClick={()=>seek(cue)}
        >Cue {cue!==null?formatTime(cue):'—'}</button>

        <div className="ml-auto flex items-center gap-2">
          <Volume2 size={17} className="text-muted"/>
          <input
            aria-label={`Deck ${label} volume`}
            type="range"
            min="0"
            max="1"
            step=".01"
            value={volume}
            onChange={e=>setVolume(Number(e.target.value))}
            className="w-24"
            style={{accentColor:color}}
          />
          <span className="w-8 text-xs text-muted">
            {Math.round(volume*100)}%
          </span>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2 border-t border-line pt-4">
        {[
          ['Detected beats',track?.tempo?.beatCount||'—'],
          ['First beat',track?`${track.tempo.firstBeat?.toFixed(2)}s`:'—'],
          ['Pitch class',track?.pitch?.dominantPitchClass||'—']
        ].map(([name,value])=>(
          <div key={name} className="rounded-lg bg-night p-3">
            <div className="text-xs text-muted">{name}</div>
            <div className="mt-1 font-bold tabular-nums">{value}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function AudioLab({initialAudioId='',initialTransition=null}){
  const [tracks,setTracks]=useState([]);
  const [jobs,setJobs]=useState(null);
  const [jobsError,setJobsError]=useState('');
  const [scanning,setScanning]=useState(false);
  useEffect(()=>{
    if(!import.meta.env.DEV)return;
    const controller=new AbortController();
    const update=()=>jobHealth(controller.signal).then(data=>{if(!controller.signal.aborted)setJobs(data);}).catch(()=>{if(!controller.signal.aborted)setJobs(null);});
    update();const timer=setInterval(update,5000);
    return ()=>{controller.abort();clearInterval(timer);};
  },[]);
  async function scan(){
    setScanning(true);setJobsError('');
    try{setJobs(await scanLibrary());}
    catch(e){setJobsError(e.message);}
    finally{setScanning(false);}
  }
  const [a,setA]=useState(initialAudioId);
  const [b,setB]=useState(initialTransition?.incoming.audioId||'');
  const [handoff,setHandoff]=useState(initialTransition);
  const [verifiedCue,setVerifiedCue]=useState(null);
  function releasePair(){setHandoff(null);setVerifiedCue(null);}
  function chooseStart(id){ releasePair();setA(id);setB(''); }
  function chooseIncoming(id){releasePair();setB(id);}
  const [crossfade,setCrossfade]=useState(.5);
  const [refresh,setRefresh]=useState(0);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');

  useEffect(()=>{
    if(!import.meta.env.DEV){
      setLoading(false);
      setError('Audio Lab is available on your local MixLab server only.');
      return;
    }

    const controller=new AbortController();

    setLoading(true);
    setError('');

    request('/library',controller.signal)
      .then(data=>{
        if(controller.signal.aborted)return;

        const list=data.tracks||[];

        setTracks(list);

        setA(old=>list.some(t=>t.audioId===old)
          ?old:initialAudioId?'':list[0]?.audioId||'');

        setB(old=>list.some(t=>t.audioId===old)
          ?old:'');

        setLoading(false);
      })
      .catch(e=>{
        if(!controller.signal.aborted){
          setError(e.message);
          setLoading(false);
        }
      });

    return ()=>controller.abort();
  },[refresh,initialAudioId]);

  return (
    <main className="mx-auto max-w-[1500px] space-y-6 px-5 py-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-accent">
            <AudioLines size={19}/>
            <span className="text-xs font-bold tracking-widest">
              MIXLAB AUDIO ENGINE
            </span>
          </div>
          <h1 className="text-3xl font-bold">Audio Lab</h1>
          <p className="mt-2 text-sm text-muted">
            Choose two recordings to compare automatic transitions or mix manually.
          </p>
        </div>
        <button
          className="btn flex items-center gap-2"
          onClick={()=>{setVerifiedCue(null);setRefresh(x=>x+1);}}
        ><RefreshCw size={16}/> Refresh library</button>
      </div>

      {import.meta.env.DEV&&<section className="panel space-y-2">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">Background audio jobs</h2>
            <p className="text-xs text-muted">{jobs?.status==='ready'?'Worker online':'Worker offline or unavailable'}{jobs?.counts&&' · '+jobs.counts.queued+' queued · '+jobs.counts.running+' running · '+jobs.counts.succeeded+' completed · '+jobs.counts.failed+' failed'}</p>
          </div>
          <button className="btn" onClick={scan} disabled={scanning}>{scanning?'Scanning…':'Scan local library'}</button>
        </div>
        {jobsError&&<p role="alert" className="text-xs text-red-300">{jobsError}</p>}
        <p className="text-xs text-muted">New files are discovered automatically while the worker runs. Refresh the library to load completed analyses.</p>
      </section>}
      {import.meta.env.DEV&&<section className="panel space-y-2"><h2 className="font-semibold">Listening Lab · experimental</h2><p className="text-sm text-muted">Start a local benchmark listening session, then compare anonymous transitions. Ratings do not change production recommendations.</p><a className="btn inline-block" href="http://127.0.0.1:8878/" target="_blank" rel="noreferrer">Open Listening Lab</a></section>}
      {loading&&<p className="text-muted">Loading local library…</p>}
      {error&&<p className="text-red-400">{error}</p>}

      {!loading&&!error&&(
        <>
          <p className="text-sm text-muted">
            {tracks.length} analyzed local recordings
            {initialAudioId&&!tracks.some(t=>t.audioId===initialAudioId)&&<span className="block text-amber-400">Selected recording is no longer available. Choose a local recording manually.</span>}
          </p>

          {handoff?<div className="panel space-y-2">
            <p className="text-sm font-semibold">Studio transition · exact recording pair</p>
            {(!a||!b)&&<p role="alert" className="text-amber-400 text-sm">A selected recording is missing. Return to Studio to validate again.</p>}
            <button className="btn" onClick={releasePair}>Exit Studio preview</button>
          </div>:tracks.length >= 2 && a ? <PairPicker key={a} tracks={tracks} a={a} b={b} setA={chooseStart} setB={setB}/> :
            <p className="text-muted">{tracks.length>=2?"Choose a starting recording to unlock previews.":"Analyze two local recordings to unlock previews."}</p>}
          {a && b && <TransitionPreview key={a+b+(handoff?.cue.planId||'')} a={a} b={b} expectedPlanId={handoff?.cue.planId} onValidated={handoff?setVerifiedCue:undefined}/>}
          {a&&b&&<AdvancedPreview key={a+b} a={a} b={b}/>}
          <div className="grid gap-5 xl:grid-cols-2">
            <Deck
              label="A"
              tracks={tracks}
              id={a}
              onSelect={chooseStart}
              plannedCue={verifiedCue?.startA??null}
              color="#36dc86"
              mixGain={Math.cos(crossfade*Math.PI/2)}
            />
            <Deck
              label="B"
              tracks={tracks}
              id={b}
              onSelect={chooseIncoming}
              plannedCue={verifiedCue?.startB??null}
              color="#60a5fa"
              mixGain={Math.sin(crossfade*Math.PI/2)}
            />
          </div>

          <section className="rounded-2xl border border-line bg-panel p-5">
            <div className="mx-auto max-w-xl space-y-4">
              <div className="flex items-center justify-between">
                <span className="font-bold text-accent">A</span>
                <h2 className="font-bold">Crossfader</h2>
                <span className="font-bold text-blue-400">B</span>
              </div>
              <input
                aria-label="Deck crossfader"
                type="range"
                min="0"
                max="1"
                step=".01"
                value={crossfade}
                onChange={e=>setCrossfade(Number(e.target.value))}
                className="w-full accent-accent"
              />
              <div className="flex items-center justify-between text-xs text-muted">
                <span>Deck A</span>
                <button
                  className="btn"
                  onClick={()=>setCrossfade(.5)}
                >Center</button>
                <span>Deck B</span>
              </div>
            </div>
          </section>

          <p className="text-center text-xs text-muted">
            Measured audio waveforms · Detected beats ·
            Independent manual decks · Tempo matching applies to previews only
          </p>
        </>
      )}
    </main>
  );
}
