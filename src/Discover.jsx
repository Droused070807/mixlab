import {useEffect, useState} from 'react';
import {Search, Plus, Music2, ArrowRight,
        ExternalLink, Loader2} from 'lucide-react';
import * as catalog from './services/localCatalog.js';
import * as discovery from './services/discovery.js';
import {playlistMatches} from './services/playlistMix.js';

function TrackRow({track, onSelect, onAdd, added}) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-[#202722] p-3">
      <div className="grid h-12 w-12 shrink-0 place-items-center rounded-lg bg-[#304033] text-accent">
        {track.cover ? (
          <img
            src={track.cover}
            alt=""
            loading="lazy"
            className="h-12 w-12 rounded-lg object-cover"
            onError={e => {
              e.currentTarget.style.display = 'none';
            }}
          />
        ) : <Music2 size={21}/>}
      </div>

      <button className="min-w-0 flex-1 text-left"
              onClick={() => onSelect(track)}>
        <div className="truncate text-sm font-semibold">
          {track.title}
        </div>
        <div className="truncate text-xs text-muted">
          {track.artists}
        </div>
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          <span className="rounded bg-[#304033] px-2 py-1 text-accent">
            {track.bpm ? `${track.bpm} BPM` : 'BPM unknown'}
          </span>
          <span className="rounded bg-[#303831] px-2 py-1">
            {track.key || 'Key unknown'}
          </span>
          {Number.isFinite(track.popularity) &&
            <span className="rounded bg-[#303831] px-2 py-1">
              Popularity {track.popularity}/100
            </span>}
          {track.timing && <span className="px-1 py-1 text-muted">
            {track.timing}
          </span>}
        </div>
      </button>

      {track.score != null && (
        <div className="text-right">
          <div className="text-lg font-bold text-accent">
            {track.score}%
          </div>
          <div className="text-[10px] text-muted">Compatibility</div>
        </div>
      )}

      <button className="btn"
        onClick={()=>onSelect(track)}>
        Find mixes
      </button>

      <a href={track.url} target="_blank"
         rel="noopener noreferrer" className="mini"
         title="Open in Spotify">
        <ExternalLink size={15}/>
      </a>

      <button className="btn" disabled={added}
              onClick={() => onAdd(track)}>
        <Plus size={15}/>{added ? 'Added' : 'Add'}
      </button>
    </div>
  );
}

export default function Discover({tracks, onAdd}) {
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('catalog');
  const [results, setResults] = useState([]);
  const [provider, setProvider] = useState('');
  const [searchWarning, setSearchWarning] = useState('');
  const [seed, setSeed] = useState(null);
  const [matches, setMatches] = useState([]);
  const [tolerance, setTolerance] = useState(6);
  const [searching, setSearching] = useState(false);
  const [loading, setLoading] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [matchError, setMatchError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setResults([]);
    setSearchError('');
    setSearchWarning('');
    setProvider('');

    if (query.trim().length < 2) {
      setSearching(false);
      return;
    }

    setSearching(true);

    const timer = setTimeout(async () => {
      try {
        const data = await discovery.search(
          query.trim(), controller.signal
        );
        if (!controller.signal.aborted) {
          setResults(data.tracks);
          setProvider(data.provider);
          setSearchWarning(data.warning || '');
        }
      } catch (e) {
        if (!controller.signal.aborted)
          setSearchError(e.message);
      } finally {
        if (!controller.signal.aborted)
          setSearching(false);
      }
    }, 300);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  useEffect(() => {
    if (!seed) return;

    if (!seed.bpm || !seed.key) {
      setLoading(false);
      setMatches([]);
      setMatchError(
        'BPM and key are unavailable for this recording.'
      );
      return;
    }
    if (scope === 'playlist') {
      setLoading(false);
      setMatchError('');
      setMatches(playlistMatches(seed, tracks, tolerance));
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setMatches([]);
    setMatchError('');

    catalog.recommend(
      seed.catalogId || seed.spotifyId, tolerance, controller.signal
    ).then(data => {
      if (!controller.signal.aborted)
        setMatches(data.recommendations);
    }).catch(e => {
      if (!controller.signal.aborted)
        setMatchError(e.message);
    }).finally(() => {
      if (!controller.signal.aborted)
        setLoading(false);
    });

    return () => controller.abort();
  }, [seed, tolerance, scope, tracks]);

  const added = new Set(tracks.map(t => t.spotifyId));

  const renderTrack = t => (
    <TrackRow key={t.spotifyId}
      track={t}
      added={added.has(t.spotifyId)}
      onSelect={setSeed}
      onAdd={onAdd}/>
  );

  return (
    <div className="mx-auto max-w-[1300px] space-y-6 px-5 py-8">
      <div>
        <div className="mb-2 text-xs font-bold uppercase tracking-[.2em] text-accent">
          Music discovery
        </div>
        <h1 className="text-4xl font-extrabold tracking-tight">
          Find your next mix<span className="text-accent">.</span>
        </h1>
        <p className="mt-2 text-sm text-muted">
          Search Spotify and discover harmonically compatible tracks.
        </p>
      </div>

      <div className="relative">
        <Search size={20} className="absolute left-4 top-4 text-muted"/>
        <input className="field !py-4 !pl-12"
          placeholder="Search a song or artist..."
          value={query}
          onChange={e => setQuery(e.target.value)}/>
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <section className="panel space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold">Search results</h2>
            {provider && (
              <span className="rounded-full bg-[#304033] px-3 py-1 text-xs text-accent">
                {provider}
              </span>
            )}
          </div>
          {searchWarning && (
            <p className="text-xs text-muted">{searchWarning}</p>
          )}
          {searching && <Loader2 className="animate-spin text-accent"/>}
          {searchError && <p className="text-sm text-red-400">{searchError}</p>}
          {results.map(renderTrack)}
          {!searching && !results.length && !searchError &&
            <p className="py-6 text-center text-sm text-muted">
              {query.trim().length < 2
                ? 'Search for a song to get started.'
                : 'No matching tracks found.'}
            </p>}
        </section>

        <section className="panel space-y-3">
          <h2 className="flex items-center gap-2 text-lg font-bold">
            <ArrowRight size={18} className="text-accent"/>
            Mix Finder
          </h2>

          {seed ? <>
            <div className="rounded-xl border border-accent bg-[#203a29] p-4">
              <div className="text-xs text-accent">Selected track</div>
              <div className="mt-3 flex items-center gap-4">
                {seed.cover && (
                  <img src={seed.cover} alt=""
                    className="h-20 w-20 rounded-lg object-cover"/>
                )}
                <div className="min-w-0">
                  <div className="text-lg font-bold">{seed.title}</div>
                  <div className="text-sm text-muted">{seed.artists}</div>
                  {seed.album && (
                    <div className="mt-1 text-xs text-muted">
                      {seed.album}
                    </div>
                  )}
                </div>
              </div>
              <div className="mt-2 text-sm text-accent">
                {seed.bpm ? `${seed.bpm} BPM` : 'BPM unknown'}
                 {' · '}{seed.key || 'Key unknown'}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                className={scope==='catalog'?'btn-primary':'btn'}
                onClick={()=>setScope('catalog')}>
                Global catalog
              </button>
              <button
                className={scope==='playlist'?'btn-primary':'btn'}
                onClick={()=>setScope('playlist')}>
                Your playlist
              </button>
            </div>

            <label className="label">Tempo tolerance</label>
            <select className="field" value={tolerance}
              onChange={e => setTolerance(Number(e.target.value))}>
              {[2,4,6,8,10,15].map(n =>
                <option key={n} value={n}>±{n} BPM</option>
              )}
            </select>

            <p className="text-xs text-muted">
              Harmonic matches · Half/double-time enabled
            </p>

            {loading && <Loader2 className="animate-spin text-accent"/>}
            {matchError && <p className="text-sm text-red-400">{matchError}</p>}
            {matches.map(renderTrack)}
            {!loading && !matches.length && !matchError &&
              <p className="text-sm text-muted">No compatible tracks found.</p>}

            <p className="text-xs text-muted">
              Compatibility is heuristic. Popularity and actual
              audio transitions are not analyzed.
            </p>
          </> : <p className="py-12 text-center text-sm text-muted">
            Select a search result to discover compatible songs.
          </p>}
        </section>
      </div>
    </div>
  );
}
