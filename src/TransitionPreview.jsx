import {useEffect, useRef, useState} from 'react';
import {jobHealth,renderJob} from './services/audioJobs.js';

const techniques = {
  SMOOTH: ['Smooth blend', 'Fade evenly across the overlap.'],
  BASS_SWAP: ['Bass swap', 'Trade the low end near the midpoint.'],
  HP_CENTER_OVERLAP: ['Filtered overlap', 'Swap bass at center and filter out Deck A.'],
  CUT: ['Quick cut', 'Switch decks at the midpoint with a short fade.']
};

async function checked(response) {
  if (response.ok) return response;
  const body = await response.json().catch(() => ({}));
  throw new Error(response.status === 404
    ? 'Preview endpoint unavailable. Restart the local MixLab API.'
    : body.detail || 'Unable to prepare the preview.');
}

export default function TransitionPreview({a, b, expectedPlanId, onValidated}) {
  const path = '/catalog-api/api/audio/transition/' + a + '/' + b;
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [active, setActive] = useState('');
  const [jobStatus,setJobStatus]=useState('');
  const [worker,setWorker]=useState(null);
  const [retry,setRetry]=useState(false);
  const clips = useRef({});
  const controller = useRef(null);

  useEffect(() => {
    const request = new AbortController();
    controller.current = request;
    const checkWorker=()=>jobHealth(request.signal).then(setWorker).catch(()=>{if(!request.signal.aborted)setWorker(null);});
    checkWorker();
    const healthTimer=setInterval(checkWorker,5000);
    fetch(path, {signal: request.signal}).then(checked)
      .then(response => response.json()).then(data=>{
        if(request.signal.aborted)return;
        if(expectedPlanId&&data.planId!==expectedPlanId)
          throw Error('Studio timing changed. Return to Studio and validate again.');
        setPlan(data);
        onValidated?.(data);
      })
      .catch(e => { if (!request.signal.aborted) setError(e.message); });
    return () => {
      clearInterval(healthTimer);
      request.abort();
      Object.values(clips.current).forEach(url => URL.revokeObjectURL(url));
      clips.current = {};
    };
  }, [path,expectedPlanId,onValidated]);

  async function select(id,legacy=false) {
    setError('');
    const signal = controller.current.signal;
    try {
      setBusy(id);
      setJobStatus(legacy?'Rendering directly…':'Submitting background job…');
      let blob;
      if(legacy){
        const response=await checked(await fetch(path+'/'+id+'?planId='+encodeURIComponent(plan.planId),{method:'POST',signal}));
        blob=await response.blob();
      }else{
        blob=await renderJob({a,b,technique:id,planId:plan.planId,retry},signal,job=>{
          if(!signal.aborted)setJobStatus(job.status==='queued'?'Queued'+(job.attempts?' · retry pending':''):job.status==='running'?'Rendering · attempt '+job.attempts:job.status);
        });
      }
      if (signal.aborted) return;
      if(clips.current[id])URL.revokeObjectURL(clips.current[id]);
      clips.current[id] = URL.createObjectURL(blob);
      setActive(id);
      setRetry(false);
      onValidated?.(plan);
    } catch (e) {
      if (!signal.aborted) {setError(e.message);setActive('');setRetry(true);onValidated?.(null);}
    } finally {
      if(!signal.aborted)setBusy('');
    }
  }

  return <section className="panel space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-bold">Transition preview</h2>
      {plan && <span className="text-xs text-accent">
        {plan.approved ? 'Listener-approved cue points' : 'Estimated from detected beats'}
      </span>}
    </div>
    {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    {!plan && !error && <p role="status">Checking beat timing…</p>}
    {plan && <>
      {worker?.status!=='ready'&&<p className="text-xs text-amber-300">Background worker is offline or not checked. Start it to process queued previews, or render once directly.</p>}
      <p className="text-sm text-muted">Deck A at {plan.startA.toFixed(2)}s · Deck B at {plan.startB.toFixed(2)}s · {plan.duration.toFixed(2)}s overlap · Deck B speed {(100 / plan.ratio).toFixed(1)}%</p>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {Object.entries(techniques).map(([id, [label, description]]) =>
          <button key={id} disabled={!!busy} aria-pressed={active === id}
            onClick={() => select(id)}
            className={'rounded-xl border p-4 text-left hover:border-accent disabled:opacity-60 ' +
              (active === id ? 'border-accent bg-accent/10' : 'border-line')}>
            <span className="font-bold">{label}</span>
            {plan.suggested === id && <span className="ml-2 text-xs text-accent">{plan.approved ? 'Listener pick' : 'Start here'}</span>}
            <span className="mt-1 block text-xs text-muted">{description}</span>
          </button>)}
      </div>
      {worker?.status!=='ready'&&<button className="btn" disabled={!!busy} onClick={()=>select(plan.suggested,true)}>Render suggested style once (direct)</button>}
      <p role="status" className="text-xs text-muted">{busy ? techniques[busy][0]+' · '+jobStatus :
        active ? techniques[active][0] + ' ready. Choose another style to compare.' : 'Choose a style to render a local WAV preview.'}</p>
      {active && <div className="flex flex-wrap items-center gap-4">
        <audio key={active} className="min-w-0 flex-1" controls src={clips.current[active]}
          onPlay={e => e.currentTarget.closest('main').querySelectorAll('audio').forEach(el => {
            if (el !== e.currentTarget) el.pause();
          })}/>
        <a className="btn" href={clips.current[active]} download={'MixLab-' + active + '.wav'}>Save WAV</a>
      </div>}
    </>}
  </section>;
}
