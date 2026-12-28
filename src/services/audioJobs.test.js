import test from 'node:test';
import assert from 'node:assert/strict';
import {awaitJob} from './audioJobs.js';

test('polls persistent states and returns only after success',async()=>{
  const statuses=['running','queued','running','succeeded'],seen=[];
  const result=await awaitJob({id:'a',status:'queued'},{
    wait:async()=>{},get:async id=>({id,status:statuses.shift()}),onStatus:job=>seen.push(job.status)
  });
  assert.equal(result.status,'succeeded');
  assert.deepEqual(seen,['queued','running','queued','running','succeeded']);
});
test('failed and timed-out jobs are not reported ready',async()=>{
  await assert.rejects(awaitJob({id:'a',status:'failed',error:'fixture'},{}),/fixture/);
  await assert.rejects(awaitJob({id:'a',status:'queued'},{maxPolls:0}),/Still processing/);
});
test('abort polling does not request additional status',async()=>{
  const controller=new AbortController();
  controller.abort();
  await assert.rejects(awaitJob({id:'a',status:'queued'},{signal:controller.signal,get:()=>assert.fail()}),{name:'AbortError'});
});
