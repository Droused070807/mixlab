# MixLab 🎧

A Spotify transition-planning website built with **React 19, Vite and Tailwind CSS**.

## Run locally

```bash
git clone https://github.com/Droused070807/mixlab.git
cd mixlab
npm install
npm run dev
```

Open **http://127.0.0.1:8000/**.

## Spotify setup

1. Create a developer app at https://developer.spotify.com/dashboard.
2. Add redirect URI **http://127.0.0.1:8000/** exactly.
3. Paste your public **Client ID** into MixLab and connect (no client secret).
4. Paste a playlist URL to import tracks.

### Current functionality

Spotify PKCE sign-in and paginated playlist import (subject to Spotify app access), manual/bulk tracks, rough BPM detection for locally selected audio, Spotify transition preset picker, illustrated waveform curves, heuristic transitions, smart reorder, local storage and JSON export.

**Limitations:** imported Spotify BPM and keys are unknown. Waveforms are illustrative, local BPM is a rough estimate, and there is no playback or direct Spotify transition syncing. This is a planner, not an audio-mixing engine.

## Updating

Run `git pull` and `npm run dev` after new commits.
