"""Convert FLAC/WAV in the playlist folders to AIFF, keeping the audio bit for bit.

Why AIFF: rekordbox drops the label, cover art and some artists of WAV files, and older CDJs
can't play FLAC. The originals are moved to .originals_before_aiff/<playlist>/.

Usage: py tools/to_aiff.py ["part of playlist name"]
"""
import re
import sys

import mutagen
import subprocess
from mutagen.aiff import AIFF
from mutagen.id3 import (APIC, COMM, TALB, TBPM, TCOM, TCON, TDRC, TIT2, TKEY, TPE1, TPE2, TPE4, TPOS, TPUB,
                         TRCK, TSRC)

from _common import FFMPEG, audio_md5, d, need_ffmpeg, playlists, shutil

FRAMES = [(TIT2, "title"), (TPE1, "artist"), (TPE2, "albumartist"), (TALB, "album"), (TCON, "genre"),
          (TSRC, "isrc"), (TRCK, "tracknumber"), (TBPM, "bpm"), (TKEY, "initialkey"), (TCOM, "composer"),
          (TPE4, "remixer"), (TPOS, "discnumber")]


def copy_tags(src, m, a):
    if src.suffix.lower() == ".wav":
        for frame in (m.tags or {}).values():
            a.tags.add(frame)
        return
    t = {k.lower(): v for k, v in m.tags.as_dict().items()} if m.tags else {}
    get = lambda k: (t.get(k) or [""])[0]
    for frame, key in FRAMES:
        v = ", ".join(t.get(key, [])) if key == "artist" else get(key)
        if v:
            a.tags.add(frame(encoding=1, text=[v]))
    label = get("label") or get("organization") or get("publisher")
    if label:
        a.tags.add(TPUB(encoding=1, text=[label]))
    dates = [x for x in (get("release_time"), get("releasedate"), get("originaldate"), get("date"), get("year")) if x]
    if dates:
        year = get("date") or dates[0]
        full = next((x for x in dates if x[:4] == year[:4] and re.fullmatch(r"\d{4}-\d\d-\d\d", x[:10])), year)
        a.tags.add(TDRC(encoding=1, text=[full[:10]]))
    if get("comment"):
        a.tags.add(COMM(encoding=1, lang="eng", desc="", text=[get("comment")]))
    for pic in m.pictures[:1]:
        a.tags.add(APIC(encoding=0, mime=pic.mime, type=3, desc="", data=pic.data))


def convert(src, backup_dir):
    dst, tmp = src.with_name(src.stem + ".aiff"), src.with_name(src.stem + ".aiff.part")
    if dst.exists() or (backup_dir / src.name).exists():
        raise RuntimeError("AIFF or backup already exists")
    try:
        m = mutagen.File(src)
        codec = "pcm_s24be" if m.info.bits_per_sample > 16 else "pcm_s16be"
        subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-map", "0:a", "-map_metadata", "-1",
                        "-c:a", codec, "-f", "aiff", str(tmp)], check=True)
        a = AIFF(tmp)
        if a.tags is None:
            a.add_tags()
        copy_tags(src, m, a)
        a.tags.update_to_v23()
        a.save(v2_version=3)   # rekordbox reads ID3v2.3 most reliably
        if audio_md5(src) != audio_md5(tmp):
            raise RuntimeError("audio differs")
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), backup_dir / src.name)
        tmp.rename(dst)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    need_ffmpeg()
    ok = bad = 0
    for c in playlists(sys.argv[1] if len(sys.argv) > 1 else ""):
        folder = d.OUTPUT_BASE / c.stem
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in (".flac", ".wav"):
                try:
                    convert(f, d.OUTPUT_BASE / ".originals_before_aiff" / c.stem)
                    ok += 1
                    print("ok ", c.stem, f.stem, flush=True)
                except Exception as e:
                    bad += 1
                    print("BAD", c.stem, f.name, "->", e, flush=True)
    print(f"Converted {ok}, failed {bad}")
