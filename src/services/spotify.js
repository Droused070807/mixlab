const ck='mixlab_spotify_client',tk='mixlab_spotify_token',vk='mixlab_spotify_verifier',sk='mixlab_spotify_state';
export const clientId=()=>localStorage.getItem(ck)||import.meta.env.VITE_SPOTIFY_CLIENT_ID||'';
export const connected=()=>Boolean(sessionStorage.getItem(tk));
const uri=()=>location.origin+'/';
const b64=bytes=>btoa(String.fromCharCode(...bytes)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
async function token(body){const r=await fetch('https://accounts.spotify.com/api/token',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(body)}),j=await r.json();if(!r.ok)throw Error(j.error_description||j.error||'Spotify authorization failed');return j;}
export async function connect(id){id=id.trim();if(!/^[a-f0-9]{32}$/i.test(id))throw Error('Enter a valid Spotify Client ID.');if(!window.isSecureContext)throw Error('Use 127.0.0.1 or HTTPS.');const verifier=b64(crypto.getRandomValues(new Uint8Array(48))),state=b64(crypto.getRandomValues(new Uint8Array(24)));localStorage.setItem(ck,id);sessionStorage.setItem(vk,verifier);sessionStorage.setItem(sk,state);const challenge=b64(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(verifier))));const params=new URLSearchParams({client_id:id,response_type:'code',redirect_uri:uri(),code_challenge_method:'S256',code_challenge:challenge,state,scope:'playlist-read-private playlist-read-collaborative'});location.assign('https://accounts.spotify.com/authorize?'+params);}
export function disconnect(){sessionStorage.removeItem(tk);}
export async function callback(){const p=new URLSearchParams(location.search),code=p.get('code'),error=p.get('error');if(!code&&!error)return false;try{if(error)throw Error('Spotify denied authorization: '+error);const verifier=sessionStorage.getItem(vk),state=sessionStorage.getItem(sk);if(!verifier||!state||state!==p.get('state'))throw Error('Authorization state mismatch. Reconnect.');const j=await token({client_id:clientId(),grant_type:'authorization_code',code,redirect_uri:uri(),code_verifier:verifier});sessionStorage.setItem(tk,JSON.stringify({...j,expires_at:Date.now()+j.expires_in*1000}));return true;}finally{sessionStorage.removeItem(vk);sessionStorage.removeItem(sk);history.replaceState({},'',location.pathname);}}
async function access(){const raw=sessionStorage.getItem(tk);if(!raw)throw Error('Connect Spotify first.');const t=JSON.parse(raw);if(Date.now()<t.expires_at-60000)return t.access_token;if(!t.refresh_token)throw Error('Session expired. Reconnect.');const j=await token({client_id:clientId(),grant_type:'refresh_token',refresh_token:t.refresh_token});const next={...t,...j,refresh_token:j.refresh_token||t.refresh_token,expires_at:Date.now()+j.expires_in*1000};sessionStorage.setItem(tk,JSON.stringify(next));return next.access_token;}
export function playlistId(input){const text=input.trim();if(/^[A-Za-z0-9]{22}$/.test(text))return text;if(text.startsWith('spotify:playlist:'))return playlistId(text.slice(17));try{const u=new URL(text);if(u.hostname==='open.spotify.com'){const m=u.pathname.match(/^\/(?:intl-[a-z]{2}\/)?playlist\/([A-Za-z0-9]{22})\/?$/);if(m)return m[1];}}catch{}throw Error('Paste a valid Spotify playlist URL.');}
export async function importPlaylist(input,progress){const id=playlistId(input),tracks=[];let next='https://api.spotify.com/v1/playlists/'+id+'/items?limit=50';let pages=0;while(next){if(++pages>200)throw Error('Playlist too large.');if(new URL(next).origin!=='https://api.spotify.com')throw Error('Unsafe pagination URL.');const r=await fetch(next,{headers:{Authorization:'Bearer '+await access()}}),j=await r.json();if(!r.ok)throw Error('Spotify '+r.status+': '+(j.error?.message||'Request failed'));for(const entry of j.items||[]){const t=entry.item||entry.track;if(!t||t.type!=='track'||t.is_local)continue;tracks.push({name:t.name+' — '+(t.artists||[]).map(a=>a.name).join(', '),title:t.name,artists:(t.artists||[]).map(a=>a.name).join(', '),isrc:t.external_ids?.isrc||'',album:t.album?.name||'',bpm:0,key:'',duration:(t.duration_ms||0)/1000,url:t.external_urls?.spotify||'',spotifyId:t.id,cover:t.album?.images?.[0]?.url||'',source:'Spotify · BPM/key unknown'});}progress?.(tracks.length);next=j.next;}if(!tracks.length)throw Error('No supported tracks found.');return tracks;}
export function camelot(key,mode){
 if(!Number.isInteger(key)||key<0||key>11||![0,1].includes(mode))return '';
 return (mode===1?['8B','3B','10B','5B','12B','7B','2B','9B','4B','11B','6B','1B']:['5A','12A','7A','2A','9A','4A','11A','6A','1A','8A','3A','10A'])[key];
}
export async function enrichTracks(tracks,progress){
 const ids=[...new Set(tracks.filter(t=>t.spotifyId&&(!t.bpm||!t.key)).map(t=>t.spotifyId))];
 const found=new Map();let warning='';
 for(let i=0;i<ids.length;i+=100){
  const r=await fetch('https://api.spotify.com/v1/audio-features?ids='+encodeURIComponent(ids.slice(i,i+100).join(',')),{headers:{Authorization:'Bearer '+await access()}});
  if(!r.ok){warning=[403,404].includes(r.status)?'Spotify audio features unavailable for this app. Use manual metadata or local audio.': 'Metadata lookup stopped (HTTP '+r.status+').';break;}
  const j=await r.json();
  for(const f of j.audio_features||[])if(f?.id)found.set(f.id,f);
  progress?.(Math.min(i+100,ids.length),ids.length);
 }
 let updated=0;
 const next=tracks.map(t=>{const f=found.get(t.spotifyId);if(!f)return t;const bpm=t.bpm||(Number.isFinite(f.tempo)&&f.tempo>0&&f.tempo<=300?Math.round(f.tempo*10)/10:0),key=t.key||camelot(f.key,f.mode);if(bpm===t.bpm&&key===t.key)return t;updated++;return {...t,bpm,key,source:'Spotify audio features · existing values preserved'};});
 return {tracks:next,updated,warning};
}

export async function searchTracks(query, signal) {
  const params = new URLSearchParams({
    q: query.trim(),
    type: 'track',
    limit: 10
  });

  const response = await fetch(
    'https://api.spotify.com/v1/search?' + params,
    {
      headers: {
        Authorization: 'Bearer ' + await access()
      },
      signal
    }
  );

  const data = await response.json();

  if (!response.ok) {
    throw Error(
      'Spotify search HTTP ' + response.status +
      ': ' + (data.error?.message || 'Request failed')
    );
  }

  return (data.tracks?.items || [])
    .filter(t => t?.id && !t.is_local)
    .map(t => ({
      spotifyId: t.id,
      isrc: t.external_ids?.isrc || '',
      explicit: typeof t.explicit === 'boolean'
        ? t.explicit : null,
      name: t.name + ' — ' +
        (t.artists || []).map(a => a.name).join(', '),
      title: t.name,
      artists: (t.artists || []).map(a => a.name).join(', '),
      artistIds: (t.artists || []).map(a => a.id),
      album: t.album?.name || '',
      cover: t.album?.images?.[0]?.url || '',
      duration: (t.duration_ms || 0) / 1000,
      popularity: Number.isFinite(t.popularity)
        ? t.popularity : null,
      url: t.external_urls?.spotify ||
        'https://open.spotify.com/track/' + t.id,
      bpm: 0,
      key: '',
      source: 'Spotify · BPM/key unknown'
    }));
}

const artworkCache = new Map();
let artworkBlockedUntil = 0;

export async function recommendationArtwork(tracks, signal, onUpdate) {
  if (!connected()) return;

  for (const track of tracks) {
    if (signal?.aborted) return;

    const id = track.spotifyId;
    if (!/^[A-Za-z0-9]{22}$/.test(id || '')) continue;

    if (track.cover) continue;

    if (artworkCache.has(id)) {
      onUpdate(id, artworkCache.get(id));
      continue;
    }

    if (Date.now() < artworkBlockedUntil) return;

    try {
      const response = await fetch(
        'https://api.spotify.com/v1/tracks/' + id,
        {
          headers: {
            Authorization: 'Bearer ' + await access()
          },
          signal
        }
      );

      if (response.status === 429) {
        const retry = Number(response.headers.get('Retry-After'));
        artworkBlockedUntil = Date.now() +
          (Number.isFinite(retry) && retry > 0 ? retry : 60) * 1000;
        return;
      }

      if ([401, 403].includes(response.status)) return;

      if (response.ok) {
        const data = await response.json();

        if (data.id === id && !signal?.aborted) {
          const metadata = {
            cover: data.album?.images?.[0]?.url || '',
            album: data.album?.name || '',
            popularity: Number.isFinite(data.popularity)
              ? data.popularity : null
          };

          if (artworkCache.size >= 500) {
            artworkCache.delete(artworkCache.keys().next().value);
          }

          artworkCache.set(id, metadata);
          onUpdate(id, metadata);
        }
      }

      await new Promise(resolve => setTimeout(resolve, 250));

    } catch (error) {
      if (signal?.aborted) return;
      console.warn('Artwork lookup stopped', error);
      return;
    }
  }
}
