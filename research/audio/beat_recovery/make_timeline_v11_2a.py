"""Render a compact, source-linked research timing timeline."""
import html
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
source_name = sys.argv[1] if len(sys.argv)>1 else 'musical_structure_v11_2a.json'
output_name = sys.argv[2] if len(sys.argv)>2 else 'timeline_v11_2a.html'
tracks = json.loads((BASE/source_name).read_text())['tracks']
parts=['<!doctype html><meta charset="utf-8"><title>MixLab V11.2A timing timelines</title><style>body{font:15px system-ui;background:#101218;color:#eee;margin:24px}svg{width:100%;background:#191d26;margin:16px 0 38px} .note{color:#bbb}</style><h1>MixLab V11.2A · musical timing</h1><p class="note">Cyan ticks: beats. White lines: downbeats. Yellow lines: unverified feature-change boundaries. Red bars: irregular beat counts. Energy is measured STFT RMS per bar. Vocal activity is unknown.</p>']
for label,track in tracks.items():
    dur=track['durationSeconds']; scale=1300/dur; b=track['bars']; energies=[x['features'][0] for x in b]; low=min(energies); high=max(energies)
    svg=['<svg viewBox="0 0 1360 310" xmlns="http://www.w3.org/2000/svg">',f'<text x="30" y="25" fill="white" font-size="18">{html.escape(label.replace("_"," ").title())}</text>']
    for tick in range(0,int(dur)+1,30):
        x=30+tick*scale;svg.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="35" y2="290" stroke="#444"/><text x="{x:.2f}" y="305" fill="#aaa" font-size="11">{tick}s</text>')
    for beat in track['beats']:
        x=30+beat*scale;svg.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="48" y2="70" stroke="#37cadd" stroke-width=".7"/>')
    for db in track['downbeats']:
        x=30+db*scale;svg.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="45" y2="92" stroke="#eee" stroke-width="1.1"/>')
    for bar in b:
        x=30+bar['start']*scale; w=max(1,(bar['end']-bar['start'])*scale);h=10+80*(bar['features'][0]-low)/max(high-low,1e-9)
        svg.append(f'<rect x="{x:.2f}" y="{225-h:.2f}" width="{w:.2f}" height="{h:.2f}" fill="#66aaff" opacity=".58"/>')
        if bar['beatCount']!=4:svg.append(f'<rect x="{x:.2f}" y="95" width="{w:.2f}" height="18" fill="#ee5555"/>')
    for bound in track['boundaries']:
        x=30+bound['seconds']*scale;svg.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="115" y2="225" stroke="#ffdb55" stroke-width="2"><title>{html.escape(bound["type"])} @ {bound["seconds"]:.2f}s; novelty {bound["novelty"]:.2f}; four-beat region {bound["localFourBeatGrid"]}</title></line>')
    svg.append('<rect x="30" y="244" width="1300" height="28" fill="#555"/><text x="38" y="263" fill="white" font-size="12">VOCAL ACTIVITY UNKNOWN · no validated fingerprint-matched measurement</text></svg>')
    parts.append(f'<h2>{html.escape(label.replace("_"," ").title())}</h2>'+''.join(svg))
parts.append('<p class="note">Method and numeric values: <a href="musical_structure_v11_2a.json">musical_structure_v11_2a.json</a>. Boundaries remain unverified research signals.</p>')
(BASE/output_name).write_text('\n'.join(parts))
