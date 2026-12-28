import TasteDashboard from './TasteDashboard';
import {useEffect, useState} from 'react';
import {Search, Plus, Music2, ArrowRight,
        ExternalLink, Loader2} from 'lucide-react';
import * as catalog from './services/localCatalog.js';
import * as discovery from './services/discovery.js';
import * as spotify from './services/spotify.js';
import {transitionLabel} from './services/recommendationLabels.js';

function hasMixMetadata(track) {
  return Number.isFinite(Number(track.bpm)) &&
    Number(track.bpm) > 0 &&
    Boolean(track.key);
}

function TrackRow({track, onSelect, onAdd, added, addedIds}) {
  const ready = hasMixMetadata(track);
  const alternates = track.alternateReleases || [];

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-line bg-[#202722] p-3">

      {/* Artwork, title and compatibility */}
      <div className="flex items-start gap-3">
        <div className="relative grid h-12 w-12 shrink-0 place-items-center overflow-hidden rounded-lg bg-[#304033] text-accent">
          <Music2 size={21}/>
          {track.cover && (
            <img
              src={track.cover}
              alt=""
              loading="lazy"
              className="absolute inset-0 h-full w-full object-cover"
              onError={e => {
                e.currentTarget.style.display = 'none';
              }}
            />
          )}
        </div>

        <button
          className="min-w-0 flex-1 text-left"
          onClick={() => onSelect(track)}
        >
          <div className="break-words text-sm font-semibold leading-snug">
            {track.title}
          </div>
          <div className="mt-1 break-words text-xs text-muted">
            {track.artists}
          </div>
        </button>

        {track.score != null && (
          <div className="shrink-0 text-right">
            <div className="text-xl font-bold leading-none text-accent">
              {track.score}
              <span className="text-xs text-muted">/100</span>
            </div>
            <div className="mt-1 text-[10px] text-muted">
              Metadata fit
            </div>
          </div>
        )}
      </div>

      {/* Audio metadata */}
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="rounded-md bg-[#304033] px-2 py-1 text-accent">
          {track.bpm ? `${track.bpm} BPM` : 'BPM unknown'}
        </span>

        <span className="rounded-md bg-[#303831] px-2 py-1">
          {track.key || 'Key unknown'}
        </span>

        {Number.isFinite(track.energy) && (
          <span className="rounded-md bg-[#303831] px-2 py-1">
            Energy {Math.round(track.energy * 100)}
          </span>
        )}

        {track.timing && (
          <span className="rounded-md bg-[#303831] px-2 py-1 text-muted">
            {track.timing}
          </span>
        )}

        {typeof track.explicit === 'boolean' && (
          <span className="rounded-md bg-[#303831] px-2 py-1 text-muted">
            {track.explicit ? 'Explicit' : 'Clean'}
          </span>
        )}

        {Number.isFinite(track.popularity) && (
          <span className="rounded-md bg-[#303831] px-2 py-1">
            Popularity {track.popularity}/100
          </span>
        )}

        {track.assessment && <span className="rounded-md bg-[#303831] px-2 py-1 text-muted">
          {transitionLabel(track.assessment.transition)}
        </span>}
        {!ready && (
          <span className="rounded-md bg-amber-500/10 px-2 py-1 text-amber-400">
            Metadata required
          </span>
        )}
      </div>

      {/* Secondary scores */}
      {(Number.isFinite(track.styleScore) ||
        Number.isFinite(track.personalScore)) && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          {Number.isFinite(track.styleScore) && (
            <div className="text-muted">
              Style{' '}
              <span className="font-medium text-accent">
                {Math.round(track.styleScore)}/100
              </span>
            </div>
          )}

          {Number.isFinite(track.personalScore) && (
            <div className="text-muted">
              Personal taste{' '}
              <span className="font-medium text-accent">
                {track.personalScore.toFixed(1)}/100
              </span>
            </div>
          )}
        </div>
      )}

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <button
          className="btn flex-1 justify-center"
          title={ready
            ? 'Find compatible tracks'
            : 'View missing metadata requirements'}
          onClick={() => onSelect(track)}
        >
          {ready ? 'Find mixes' : 'View details'}
        </button>

        <a
          href={track.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mini shrink-0"
          title="Open in Spotify"
        >
          <ExternalLink size={15}/>
        </a>

        <button
          className="btn shrink-0"
          disabled={added}
          onClick={() => onAdd(track)}
        >
          <Plus size={15}/>
          {added ? 'Added' : 'Add'}
        </button>
      </div>

      {/* Recommendation explanation */}
      {track.reasons?.length > 0 && (
        <details className="border-t border-line pt-2">
          <summary className="cursor-pointer text-xs text-muted">
            Why this mix works
          </summary>

          <div className="mt-2 flex flex-wrap gap-2">
            {track.reasons.map(reason => (
              <span
                key={reason}
                className="rounded bg-[#304033] px-2 py-1 text-xs text-accent"
              >
                {reason}
              </span>
            ))}
          </div>

          <p className="mt-2 text-xs leading-relaxed text-muted">
            Suggested tempo adjustment: {track.tempoAdjustment > 0 ? '+' : ''}
            {track.tempoAdjustment}%
            {' · '}Try a 16-bar blend and verify phrase alignment by ear.
          </p>
        </details>
      )}

      {/* Alternate releases */}
      {alternates.length > 0 && (
        <details className="border-t border-line pt-2">
          <summary className="cursor-pointer text-xs text-muted">
            {alternates.length} alternate
            {alternates.length === 1 ? ' release' : ' releases'}
          </summary>

          <p className="my-2 text-xs text-muted">
            Similar releases grouped by recording metadata.
          </p>

          <div className="space-y-2">
            {alternates.map(alt => (
              <TrackRow
                key={alt.spotifyId}
                track={alt}
                added={addedIds?.has(alt.spotifyId)}
                addedIds={addedIds}
                onSelect={onSelect}
                onAdd={onAdd}
              />
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

export default function Discover({tracks, onAdd}) {
  const [personalStrength, setPersonalStrength] = useState(0);

  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('catalog');
  const [results, setResults] = useState([]);
  const [provider, setProvider] = useState('');
  const [searchWarning, setSearchWarning] = useState('');
  const [seed, setSeed] = useState(null);
  const [matches, setMatches] = useState([]);
  const [tolerance, setTolerance] = useState(6);
  const [ranking, setRanking] = useState('balanced');
  const [style, setStyle] = useState('similar');
  const [energy, setEnergy] = useState('maintain');
  const [diversity, setDiversity] = useState(true);
  const [remixes, setRemixes] = useState(true);
  const [instrumentals, setInstrumentals] = useState(false);
  const [live, setLive] = useState(false);
  const [filtered, setFiltered] = useState(0);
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

    if (!hasMixMetadata(seed)) {
      setLoading(false);
      setMatches([]);
      setMatchError(
        'This recording needs BPM and musical key before compatible mixes can be calculated.'
      );
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setMatches([]);
    setMatchError('');

    (
      scope === 'playlist'
        ? catalog.recommendPlaylist(seed,tracks,tolerance,controller.signal)
        : personalStrength > 0 && ranking !== 'harmonic'
        ? catalog.personalizedRecommend(
            seed.catalogId || seed.spotifyId,
            tolerance,
            tracks,
            personalStrength,
            controller.signal,
            {
              ranking, remixes, instrumentals, live,
              energy, diversity, style,
              familiar: [...new Set(tracks.map(t =>
                t.artists || t.name.split(' — ').slice(1).join(' — ')
              ).filter(Boolean))].join(';').slice(0, 8000)
            },seed
          )
        : catalog.recommend(
            seed.catalogId || seed.spotifyId,
            tolerance,
            controller.signal,
            {
              ranking, remixes, instrumentals, live,
              energy, diversity, style,
              familiar: [...new Set(tracks.map(t =>
                t.artists || t.name.split(' — ').slice(1).join(' — ')
              ).filter(Boolean))].join(';').slice(0, 8000)
            },seed
          )
    ).then(data => {
      if (!controller.signal.aborted) {
        setMatches(data.recommendations);

        if(scope!=='playlist') spotify.recommendationArtwork(
          data.recommendations,
          controller.signal,
          (id, metadata) => {
            if (!controller.signal.aborted) {
              setMatches(previous => previous.map(t =>
                t.spotifyId === id ? {...t, ...metadata} : t
              ));
            }
          }
        );
        setFiltered(Object.values(data.filtered || {})
          .reduce((a, b) => a + b, 0));
      }
    }).catch(e => {
      if (!controller.signal.aborted)
        setMatchError(e.message);
    }).finally(() => {
      if (!controller.signal.aborted)
        setLoading(false);
    });

    return () => controller.abort();
  }, [seed, tolerance, scope, tracks, ranking, remixes, instrumentals, live, energy, diversity, style, personalStrength]);

  const added = new Set(tracks.map(t => t.spotifyId));

  const renderTrack = t => (
    <TrackRow key={t.spotifyId}
      track={t}
      added={added.has(t.spotifyId)}
      addedIds={added}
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

            {!hasMixMetadata(seed) && (
              <div className="space-y-2 rounded-xl border border-amber-500/20 bg-amber-500/5 p-4">
                <div className="text-sm font-semibold text-amber-400">
                  Audio metadata required
                </div>
                <p className="text-xs text-muted">
                  This song is available in search, but its BPM
                  or musical key is missing from our catalog.
                  You can still add it to your playlist.
                </p>
                <div className="flex flex-wrap gap-2 text-xs">
                  <span className="rounded bg-[#303831] px-2 py-1">
                    BPM: {seed.bpm > 0 ? 'Available' : 'Missing'}
                  </span>
                  <span className="rounded bg-[#303831] px-2 py-1">
                    Key: {seed.key ? 'Available' : 'Missing'}
                  </span>
                </div>
              </div>
            )}

            {hasMixMetadata(seed) && <>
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

            {scope === 'catalog' && (
              

            <details className="space-y-3 rounded-xl border border-line p-3">
                <summary className="cursor-pointer text-sm font-semibold">
                  Mix settings
                  <span className="ml-2 text-xs font-normal text-muted">
                    {ranking === 'harmonic' ? 'Harmonic' :
                      ranking === 'familiar' ? 'Familiar' : 'Balanced'}
                    {' · '}{energy === 'up' ? 'Build up' :
                      energy === 'down' ? 'Cool down' : 'Maintain energy'}
                  </span>
                </summary>

                <TasteDashboard
              tracks={tracks}
              strength={personalStrength}
              onStrengthChange={setPersonalStrength}
              disabled={scope === 'playlist' || ranking === 'harmonic'}
            />

                <label className="label">Recommendation mode</label>
                <select className="field" value={ranking}
                  onChange={e => setRanking(e.target.value)}>
                  <option value="balanced">Balanced mix</option>
                  <option value="familiar">Familiar artists</option>
                  <option value="harmonic">Harmonic compatibility</option>
                </select>

                <label className="label">Musical style</label>
                <select className="field" value={style}
                  onChange={e => setStyle(e.target.value)}>
                  <option value="similar">Similar style</option>
                  <option value="strict">Prioritize similar style</option>
                  <option value="cross">Cross-style mixing</option>
                  <option value="legacy">Classic V8.6 ranking</option>
                </select>
                <p className="text-xs text-muted">
                  {ranking === 'harmonic'
                    ? 'Harmonic mode ignores style when ranking.'
                    : 'Compare audio characteristics, not verified genres.'}
                </p>

                <label className="label">Energy progression</label>

                <div className="grid grid-cols-3 gap-1">
                  {[
                    ['down', 'Cool down'],
                    ['maintain', 'Maintain'],
                    ['up', 'Build up']
                  ].map(([value, label]) => (
                    <button key={value}
                      className={energy === value ? 'btn-primary' : 'btn'}
                      onClick={() => setEnergy(value)}>
                      {label}
                    </button>
                  ))}
                </div>

                <div className="space-y-2 text-sm">
                  {[
                    ['Artist diversity', diversity, setDiversity],
                    ['Include remixes', remixes, setRemixes],
                    ['Include instrumentals', instrumentals, setInstrumentals],
                    ['Include live recordings', live, setLive]
                  ].map(([label, checked, setter]) => (
                    <label key={label} className="flex items-center gap-2">
                      <input type="checkbox" checked={checked}
                        onChange={e => setter(e.target.checked)}/>
                      {label}
                    </label>
                  ))}
                </div>

                <p className="text-xs text-muted">
                  Karaoke, tributes and duplicate songs filtered automatically.
                </p>
              </details>
            )}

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
            {scope === 'catalog' && !loading && !matchError && filtered > 0 && (
              <p className="text-xs text-accent">
                {filtered.toLocaleString()} catalog candidates filtered
              </p>
            )}
            {matches.map(renderTrack)}
            {!loading && !matches.length && !matchError &&
              <p className="text-sm text-muted">No compatible tracks found.</p>}

            <p className="text-xs text-muted">
              Metadata fits are heuristic, not probabilities.
              Energy preferences affect balanced and familiar rankings.
              Genre and actual audio transitions are not analyzed.
            </p>
            </>}
          </> : <p className="py-12 text-center text-sm text-muted">
            Select a search result to discover compatible songs.
          </p>}
        </section>
      </div>
    </div>
  );
}
