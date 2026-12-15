"""Check that every downloaded song really is the Spotify song, by comparing the audio.

Looks for Spotify's 30-second preview clip inside each file (no Spotify account needed). Score guide:
  0.6 and up   the same song (extended versions still match)
  0.2 to 0.6   unclear: often another edit or version, listen to it
  under 0.2    probably the wrong song, or the same song at another speed
Titles and tags can't tell: wrong songs with perfect tags have been found this way.

Usage: py tools/check_songs.py ["part of playlist name"]
"""
import re
import subprocess
import sys
import time

import numpy as np
import requests

from _common import FFMPEG, need_ffmpeg, tracks

RATE, HOP, SIZE, BANDS = 11025, 256, 1024, 40
_edges = np.geomspace(100, 5000, BANDS + 1)
_freqs = np.fft.rfftfreq(SIZE, 1 / RATE)
_index = [(i := np.searchsorted(_freqs, lo), max(i + 1, np.searchsorted(_freqs, hi)))
          for lo, hi in zip(_edges, _edges[1:])]


def features(source):
    """Loudness changes per frequency band over time. `source` is a path, or bytes of an audio file."""
    piped = isinstance(source, bytes)
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", "-" if piped else str(source), "-ac", "1", "-ar", str(RATE),
                          "-f", "f32le", "-"], input=source if piped else None, capture_output=True).stdout
    x = np.frombuffer(raw, dtype="<f4")
    count = (len(x) - SIZE) // HOP
    if count < 100:
        raise RuntimeError("could not read the audio")
    s, window = np.empty((count, BANDS), "f4"), np.hanning(SIZE)
    for start in range(0, count, 2000):
        rows = np.arange(start, min(count, start + 2000))
        power = np.abs(np.fft.rfft(x[rows[:, None] * HOP + np.arange(SIZE)] * window)) ** 2
        for j, (a, b) in enumerate(_index):
            s[rows, j] = power[:, a:b].sum(1)
    s = np.log(s + 1e-6)
    change = s[2:] - s[:-2]
    return change - change.mean(1, keepdims=True)


def best_match(clip, song):
    if len(song) < len(clip):
        return 0.0
    n = 1 << int(np.ceil(np.log2(len(song) + len(clip))))
    corr = np.zeros(len(song) - len(clip) + 1)
    energy = np.zeros_like(corr)
    for j in range(BANDS):
        corr += np.fft.irfft(np.fft.rfft(song[:, j], n) * np.conj(np.fft.rfft(clip[:, j], n)), n)[:len(corr)]
        total = np.r_[0, np.cumsum(song[:, j].astype("f8") ** 2)]
        energy += total[len(clip):] - total[:-len(clip)]
    score = corr / np.sqrt(energy * (clip.astype("f8") ** 2).sum() + 1e-9)
    # Near-silent stretches give tiny energy, so dividing by it could push a wrong song above 1: skip them.
    score[energy < 0.05 * np.median(energy)] = 0.0
    return float(score.max())


def preview(uri):
    page = requests.get("https://open.spotify.com/embed/track/" + uri.split(":")[-1],
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    page.raise_for_status()
    m = re.search(r'"audioPreview":\{"url":"([^"]+)"', page.text)
    if not m:
        return None
    clip = requests.get(m[1], timeout=25)
    clip.raise_for_status()
    time.sleep(1)   # be gentle with Spotify
    return features(clip.content)


if __name__ == "__main__":
    need_ffmpeg()
    clips, results = {}, []
    for playlist, r, f in tracks(sys.argv[1] if len(sys.argv) > 1 else ""):
        name = f"{r['Artist Name(s)']} - {r['Track Name']}"
        if not f:
            print("MISSING ", playlist, "|", name, flush=True)
            continue
        uri = r["Track URI"]
        try:
            if uri not in clips:
                clips[uri] = preview(uri)
            if clips[uri] is None:
                print("NO CLIP ", playlist, "|", name, flush=True)
                continue
            results.append((best_match(clips[uri], features(f)), playlist, f.name))
            print(f"{results[-1][0]:.2f}    ", playlist, "|", f.name, flush=True)
        except Exception as e:
            print("ERROR   ", playlist, "|", name, "->", e, flush=True)
    doubtful = sorted(x for x in results if x[0] < 0.6)
    print(f"\n{len(results)} compared, {len(doubtful)} to check by ear:")
    for score, playlist, name in doubtful:
        print(f"  {score:.2f}  {playlist} | {name}")
