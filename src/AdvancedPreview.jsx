import {useEffect,useRef,useState} from 'react';
import {renderJob} from './services/audioJobs.js';

export default function AdvancedPreview({a,b}){
  const [data,setData]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[clip,setClip]=useState('');
  const controller=useRef(null),url=useRef('');
  useEffect(()=>{
    const c=new AbortController();controller.current=c;
    fetch('/catalog-api/api/audio/advanced/'+a+'/'+b,{signal:c.signal})
      .then(r=>r.ok?r.json():null).then(d=>{if(!c.signal.aborted)setData(d);}).catch(()=>{});
    return ()=>{c.abort();if(url.current)URL.revokeObjectURL(url.current);};
  },[a,b]);
  if(!data||data.status==='disabled')return null;
  const cue=data.candidate;
  async function render(){
    setError('');setBusy(true);
    const signal=controller.current.signal;
    try{
      const blob=await renderJob({a,b,technique:cue.suggested,planId:cue.planId,retry:true,mode:'experimental'},signal,()=>{});
      if(signal.aborted)return;
      if(url.current)URL.revokeObjectURL(url.current);
      url.current=URL.createObjectURL(blob);setClip(url.current);
    }catch(e){if(!signal.aborted)setError(e.message);}
    finally{if(!signal.aborted)setBusy(false);}
  }
  return <section className="panel space-y-3">
    <h2 className="text-lg font-bold">Experimental transition</h2>
    <p className="text-xs text-muted">Separate challenger, not listener validated or used for default recommendations.</p>
    {!cue?<p className="text-sm text-muted">{data.reason}</p>:<>
      <div className="grid grid-cols-2 gap-3 text-sm">
        <div>Outgoing cue <strong>{cue.startA.toFixed(2)}s</strong></div>
        <div>Incoming cue <strong>{cue.startB.toFixed(2)}s</strong></div>
        <div>Grid drift p95 <strong>{cue.beatDriftP95Ms.toFixed(1)}ms</strong></div>
        <div>Predicted vocal overlap <strong>{cue.vocalCollisionPct==null?'Unknown':cue.vocalCollisionPct+'%'}</strong></div>
      </div>
      <p className="text-xs text-muted">{cue.candidateCount} timing candidates · {cue.suggested==='CUT'?'Quick cut':'Smooth blend'} suggested · stereo DSP, not isolated stem mixing.</p>
      <button className="btn" disabled={busy} onClick={render}>{busy?'Waiting for background render…':'Render experimental preview'}</button>
      {clip&&<audio controls src={clip} className="w-full" onPlay={e=>e.currentTarget.closest('main').querySelectorAll('audio').forEach(el=>{if(el!==e.currentTarget)el.pause();})}/>}
      {error&&<p role="alert" className="text-sm text-red-300">{error}</p>}
    </>}
  </section>;
}
