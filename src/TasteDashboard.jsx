import { useEffect, useState } from 'react';
import * as catalog from './services/localCatalog';

function Metric({ label, value }) {
  const available = typeof value === 'number'
    && Number.isFinite(value);

  const percent = available
    ? Math.round(value * 100)
    : 0;

  return (
    <div>
      <div className="flex justify-between text-xs mb-2">
        <span className="text-zinc-400">{label}</span>
        <span className="font-medium text-white">
          {available ? `${percent}%` : 'Unavailable'}
        </span>
      </div>
      <div className="h-1.5 bg-white/10 rounded-full overflow-hidden">
        <div
          className="h-full bg-emerald-400 rounded-full transition-all duration-500"
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}

export default function TasteDashboard({
  tracks,
  strength,
  onStrengthChange,
  disabled = false
}) {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();

    setProfile(null);
    setError('');

    if (!tracks.length) {
      setLoading(false);
      return;
    }

    setLoading(true);

    catalog.profile(tracks, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) {
          setProfile(data);
        }
      })
      .catch(e => {
        if (!controller.signal.aborted) {
          setError(e.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [tracks]);

  const features = profile?.audioProfile?.features || {};

  return (
    <details className="rounded-2xl border border-white/10 bg-white/[0.03] overflow-hidden">
      <summary className="cursor-pointer select-none p-4 flex items-center justify-between gap-3">
        <div>
          <div className="text-sm font-semibold text-white">
            Your Taste
          </div>
          <div className="text-xs text-zinc-500 mt-1">
            Playlist intelligence
          </div>
        </div>
        <span className="text-xs text-zinc-400">
          {profile ? `${profile.playlistTracks} tracks` : 'View profile'}
        </span>
      </summary>

      <div className="px-4 pb-4 space-y-5">
        {loading && (
          <p className="text-xs text-zinc-400">
            Analyzing your playlist…
          </p>
        )}

        {error && (
          <p className="text-xs text-amber-400">
            Taste profile unavailable: {error}
          </p>
        )}

        {!tracks.length && (
          <p className="text-xs text-zinc-400">
            Import a playlist to build your taste profile.
          </p>
        )}

        {profile && (
          <>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-xl bg-white/5 p-3">
                <div className="text-xl font-semibold text-white">
                  {profile.playlistTracks}
                </div>
                <div className="text-xs text-zinc-500">
                  Playlist tracks
                </div>
              </div>

              <div className="rounded-xl bg-white/5 p-3">
                <div className="text-xl font-semibold text-emerald-400">
                  {profile.metadataCoverage.toFixed(1)}%
                </div>
                <div className="text-xs text-zinc-500">
                  Metadata coverage
                </div>
              </div>
            </div>

            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-500 mb-3">
                Top artists
              </div>

              <div className="space-y-3">
                {profile.topArtists.slice(0, 5).map((artist, i) => (
                  <div key={artist.artist} className="flex items-center gap-3">
                    <span className="text-xs text-zinc-500 w-4">
                      {i + 1}
                    </span>
                    <div className="flex-1 min-w-0">
                      <div className="text-sm text-white capitalize truncate">
                        {artist.artist}
                      </div>
                      <div className="text-xs text-zinc-500">
                        {artist.tracks} playlist appearances
                      </div>
                    </div>
                    <span className="text-xs font-medium text-emerald-400">
                      {artist.affinity.toFixed(0)}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="border-t border-white/10 pt-4 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-500">
                Audio fingerprint
              </div>

              <Metric label="Energy" value={features.energy}/>
              <Metric label="Danceability" value={features.danceability}/>
              <Metric label="Positivity" value={features.valence}/>
              <Metric label="Speechiness" value={features.speechiness}/>
              <Metric label="Acousticness" value={features.acousticness}/>

              <p className="text-[11px] text-zinc-500">
                Based on {profile.profileTracks} matched catalog recordings.
              </p>
            </div>
          </>
        )}

        <div className="border-t border-white/10 pt-4">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-medium text-white">
              Personalization
            </span>
            <span className="text-[10px] text-amber-400 bg-amber-400/10 rounded-full px-2 py-1">
              Experimental
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2">
            {[
              [0, 'Off'],
              [.10, 'Subtle'],
              [.25, 'Balanced'],
              [.60, 'Strong']
            ].map(([value, label]) => (
              <button
                key={value}
                disabled={disabled || !profile?.playlistTracks}
                onClick={() => onStrengthChange(value)}
                className={`rounded-xl py-2.5 text-xs font-medium border transition-colors disabled:opacity-40 ${
                  strength === value
                    ? 'bg-emerald-400/10 border-emerald-400/40 text-emerald-400'
                    : 'bg-white/5 border-white/10 text-zinc-400 hover:bg-white/10'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <p className="text-[11px] text-zinc-500 mt-3 leading-relaxed">
            Personalization can boost highly compatible tracks.
            It never penalizes unfamiliar artists.
            Results may remain unchanged.
          </p>

          {disabled && (
            <p className="text-[11px] text-amber-400 mt-2">
              Available in global catalog recommendations
              outside harmonic-only mode.
            </p>
          )}
        </div>
      </div>
    </details>
  );
}
