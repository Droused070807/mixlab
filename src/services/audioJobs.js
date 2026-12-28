const BASE='/catalog-api/api/audio/jobs';

async function request(path,signal,options={}){
  const response=await fetch(BASE+path,{...options,signal});
  if(!response.ok){
    const payload=await response.json().catch(()=>({}));
    throw Error(typeof payload.detail==='string'?payload.detail:'Audio job API: '+response.status);
  }
  return response.json();
}
export const jobHealth=signal=>request('/health',signal);
export const scanLibrary=signal=>request('/scan',signal,{method:'POST'});

export function delay(ms,signal){
  return new Promise((resolve,reject)=>{
    if(signal?.aborted){reject(signal.reason);return;}
    const abort=()=>{clearTimeout(timer);reject(signal.reason);};
    const timer=setTimeout(()=>{signal?.removeEventListener('abort',abort);resolve();},ms);
    signal?.addEventListener('abort',abort,{once:true});
  });
}

// Poll a persisted job; leaving the page stops polling, not server work.
export async function awaitJob(initial,{get,wait=delay,signal,onStatus=()=>{},maxPolls=300}){
  let job=initial;
  for(let i=0;i<=maxPolls;i++){
    if(signal?.aborted)throw signal.reason;
    onStatus(job);
    if(job.status==='succeeded')return job;
    if(job.status==='failed')throw Error(job.error||'Audio job failed.');
    if(!['queued','running'].includes(job.status))throw Error('Unknown audio job status.');
    if(i===maxPolls)throw Error('Still processing. Select the same technique later to reconnect.');
    await wait(2000,signal);
    job=await get(job.id,signal);
  }
}

export async function renderJob({a,b,technique,planId,retry,mode="baseline"},signal,onStatus){
  const initial=await request('/render',signal,{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({a,b,technique,planId,retry,mode})
  });
  const job=await awaitJob(initial,{get:(id,s)=>request('/'+id,s),signal,onStatus});
  const response=await fetch(BASE+'/'+job.id+'/wav',{signal});
  if(!response.ok){
    const body=await response.json().catch(()=>({}));
    throw Error(body.detail||'Unable to retrieve rendered preview.');
  }
  return response.blob();
}
