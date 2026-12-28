import {useEffect, useState} from 'react';
import {recommendAudio} from './services/localCatalog.js';
import {transitionLabel} from './services/recommendationLabels.js';

const storageKey = 'mixlab.pairVotes.v1';

function readVotes() {
  try {
    const votes = JSON.parse(localStorage.getItem(storageKey) || '{}');
    return Object.fromEntries(Object.entries(votes).filter(([, v]) =>
      ['like', 'avoid', 'neutral'].includes(v)));
  } catch { return {}; }
}

export default function PairPicker({tracks, a, b, setA, setB}) {
  const [mode, setMode] = useState('classic');
  const [votes, setVotes] = useState(readVotes);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [temporary, setTemporary] = useState(false);

  useEffect(() => {
    if (!a) return;
    const controller = new AbortController();
    const {signal} = controller;
    setError('');
    recommendAudio(a,mode,votes,signal).then(response=>{
      const data=response.recommendations;
      if (signal.aborted) return;
      setRows(data);
      setB(previous => previous || data.find(row => row.eligible)?.audioId || '');
    }).catch(e => { if (!signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [a, votes, tracks, setB, mode]);

  const names = new Map(tracks.map(t => [t.audioId, t.title + ' — ' + t.artist]));
  const picks = rows?.filter(row => row.assessment?.eligible ?? row.eligible).slice(0, 3);
  const selected = rows?.find(row => row.audioId === b);

  function rate(vote) {
    const next = {...votes, [[a,b].sort().join(':')]: vote};
    try { localStorage.setItem(storageKey, JSON.stringify(next)); }
    catch { setTemporary(true); }
    setVotes(next);
  }

  return <section className="panel space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-bold">What fits next?</h2>
      <select aria-label="Starting track" className="field max-w-md" value={a}
        onChange={e => setA(e.target.value)}>
        <option value="">Choose Deck A</option>
        {tracks.map(t => <option key={t.audioId} value={t.audioId}>A · {names.get(t.audioId)}</option>)}
      </select>
    </div>
    <div className="flex flex-wrap items-center gap-3">
      <label className="text-sm" htmlFor="pair-ranking">Ranking</label>
      <select id="pair-ranking" value={mode} className="rounded-lg border border-line bg-night p-2 text-sm"
        onChange={event => { setRows(null); setB(''); setMode(event.target.value); }}>
        <option value="personal">Personalized · Experimental</option>
        <option value="two_stage">Two-stage · Discovery then DJ fit</option>
        <option value="hybrid">Hybrid · CLAP + EffNet</option>
        <option value="classic">Classic MixLab</option>
      </select>
      {rows && mode === 'personal' && <small className="text-muted">
        {rows.some(r => r.trainingCount) ?
          'Classic blended with ' + rows.find(r => r.trainingCount).trainingCount + ' song-fit ratings. Weak matches are skipped.' :
          'No personalized matches available. Using Classic where possible.'}
      </small>}
      {rows && mode === 'two_stage' && <small className="text-muted">
        {rows.some(r => r.discoveryRank)
          ? 'CLAP + EffNet shortlisted ' + rows.filter(r => r.shortlisted && r.discoveryRank).length +
            ' of ' + rows.filter(r => r.discoveryRank).length + ' playable matches. Scores reflect DJ fit and your preferences.'
          : 'No indexed matches available. Using classic scoring.'}
      </small>}
      {rows && mode === 'hybrid' && <small className="text-muted">
        {rows.filter(r => r.engine === 'hybrid').length} of {rows.filter(r => r.scores).length} playable pairs scored with both models
      </small>}
    </div>
    {error && <p role="alert">{error}</p>}
    {a && !rows && !error && <p role="status">Comparing recordings…</p>}
    {picks?.length === 0 && <p>No strong match for this track. Try a different starting track or choose Deck B manually.</p>}
    <div className="grid gap-3 md:grid-cols-3">
      {picks?.map(row => <button key={row.audioId} aria-pressed={row.audioId === b}
        className={'min-w-0 rounded-xl border p-4 text-left hover:border-accent ' +
          (row.audioId === b ? 'border-accent bg-accent/10' : 'border-line')}
        onClick={() => setB(row.audioId)}>
        <span className="flex items-center justify-between text-xs text-accent">
          {row.vote === 'like' ? 'Liked pair' : row.approved ? 'Approved transition' : 'Suggested'}
          <strong>{row.assessment.rankScore}/100</strong>
        </span>
        {mode !== 'classic' && row.engine === 'classic' && <small>Classic fallback</small>}
        <span className="my-2 block break-words font-bold">{names.get(row.audioId)}</span>
        <span className="text-xs text-muted">Closest in {Object.entries(row.scores)
          .sort((x,y) => y[1]-x[1]).slice(0,2).map(([key]) => key.toLowerCase()).join(' and ')}</span>
      </button>)}
    </div>
    {selected && <div className="space-y-2 border-t border-line pt-4">
      <p className="text-sm font-semibold">B · {names.get(b)}</p>
      {mode !== 'classic' && selected.engine === 'classic' && <p className="text-xs text-muted">Using Classic because the model or track index is unavailable.</p>}
      {selected.engine === 'personal' && <p className="text-xs text-muted">
        Estimated song fit {selected.fitEstimate.toFixed(1)}/5 · Classic {selected.classicScore}/100
        {!selected.eligible && selected.vote !== 'avoid' && ' · Below recommendation threshold'}
      </p>}
      {mode === 'two_stage' && selected.models && <p className="text-xs text-muted">
        Discovery · CLAP {selected.models.CLAP} · EffNet {selected.models.EffNet}
        {selected.discoveryRank && ' · Rank ' + selected.discoveryRank}
        {selected.shortlisted === false && ' · Outside shortlist'}
      </p>}
      {selected.assessment && <p className="text-xs text-muted">{transitionLabel(selected.assessment.transition)}</p>}
      {selected.scores && <p className="text-xs text-muted">{Object.entries(selected.scores)
        .map(([label,score]) => label + ' ' + score).join(' · ')}
        {!!selected.adjustment && ' · Taste ' + (selected.adjustment > 0 ? '+' : '') + selected.adjustment}</p>}
      {selected.vote === 'avoid' && <p className="text-sm text-amber-300">Excluded from suggestions in both directions. You can still preview it manually.</p>}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>Do these songs fit together?</span>
        {Object.entries({like:'Good pair', avoid:'Poor pair', neutral:'Clear preference'}).map(([id,label]) =>
          <button key={id} aria-pressed={selected.vote === id} onClick={() => rate(id)}
            className={'btn ' + (id !== 'neutral' && selected.vote === id ? 'text-accent ring-1 ring-accent' : '')}>{label}</button>)}
      </div>
      {temporary && <p>Browser storage unavailable. Feedback lasts for this selection only.</p>}
    </div>}
    <p className="text-xs text-muted">Audio scores estimate compatibility out of 100, not rendered quality. Pair preferences apply both ways and are saved in this browser.</p>
  </section>;
}
