"""Count the songs per playlist: present, missing and low quality (lossy under 230 kbps).

Usage: py tools/status.py ["part of playlist name"]
"""
import sys
from collections import defaultdict

import mutagen

from _common import tracks

if __name__ == "__main__":
    stats = defaultdict(lambda: [0, [], []])
    for playlist, r, f in tracks(sys.argv[1] if len(sys.argv) > 1 else ""):
        s = stats[playlist]
        if not f:
            s[1].append(f"{r['Artist Name(s)'].split(';')[0]} - {r['Track Name']}")
            continue
        s[0] += 1
        if f.suffix.lower() in (".mp3", ".m4a") and mutagen.File(f).info.bitrate < 230_000:
            s[2].append(f.name)
    for playlist, (n, missing, low) in stats.items():
        print(f"{playlist}: {n}/{n + len(missing)} present, {len(low)} low quality")
        for x in missing:
            print("   missing:", x)
