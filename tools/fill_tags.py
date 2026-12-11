"""Fill in missing song details (title, artist, album, label, date, ISRC, cover) from the playlist CSVs.

Details a file already has are kept. The genre is only filled when empty. The audio isn't touched.

Usage: py tools/fill_tags.py ["part of playlist name"]            (shows what would change)
       py tools/fill_tags.py ["part of playlist name"] --apply    (changes the files)
"""
import re
import sys

import mutagen
import requests
from mutagen.flac import Picture
from mutagen.id3 import APIC, TALB, TCON, TDRC, TIT2, TPE1, TPUB, TSRC
from mutagen.mp4 import MP4Cover

from _common import d, tracks

ID3 = {"title": TIT2, "artist": TPE1, "album": TALB, "label": TPUB, "date": TDRC, "genre": TCON, "isrc": TSRC}
MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "date": "\xa9day", "genre": "\xa9gen",
       "label": "----:com.apple.iTunes:LABEL", "isrc": "----:com.apple.iTunes:ISRC"}
FLAC = {"label": ("label", "organization", "publisher"), "date": ("date", "year")}
JUNK = re.compile(r"^\W*(https?://)?(www\.)?[\w-]+(\.[\w-]+)*\.(com|org|net|ru|site|me|info)/?\W*$", re.I)


def usable(v):
    return bool(str(v).strip()) and not JUNK.match(str(v))


def wanted(r):
    get = lambda k: (r.get(k) or "").strip()
    genres = [g.strip() for g in get("Genres").split(",") if g.strip()]
    w = {"title": get("Track Name"), "artist": ", ".join(a.strip() for a in get("Artist Name(s)").split(";") if a.strip()),
         "album": get("Album Name"), "label": get("Record Label"), "date": get("Release Date"),
         "genre": genres[0].title() if genres else "", "isrc": get("ISRC")}
    return {k: v for k, v in w.items() if v and not re.fullmatch(r"\d+ Records DK\d*", v)}


def cover(uri):
    try:
        info = requests.get("https://open.spotify.com/oembed",
                            params={"url": "https://open.spotify.com/track/" + uri.split(":")[-1]}, timeout=20).json()
        img = requests.get(info["thumbnail_url"], timeout=20)
        img.raise_for_status()
        return img.content
    except Exception as e:
        print("   no cover:", e)
        return None


def process(playlist, r, f, apply):
    ext = f.suffix.lower()
    if ext not in (".flac", ".m4a", ".mp3", ".aiff", ".wav"):
        return False
    m = mutagen.File(f)
    if m.tags is None:
        m.add_tags()
    t = m.tags
    if ext == ".flac":
        has = lambda k: any(usable(v) for n in FLAC.get(k, (k,)) for v in (t.get(n) or []))
        has_art = bool(m.pictures)
    elif ext == ".m4a":
        has = lambda k: bool(t.get(MP4[k]))
        has_art = bool(t.get("covr"))
    else:
        has = lambda k: bool(t.get(ID3[k].__name__)) and usable(t[ID3[k].__name__])
        has_art = bool(t.getall("APIC"))
    add = {k: v for k, v in wanted(r).items() if not has(k)}
    if not add and has_art:
        return False
    print(playlist, "|", f.name, "|", ", ".join(sorted(add) + ([] if has_art else ["cover"])), flush=True)
    if not apply:
        return True
    img = None if has_art else cover(r.get("Track URI", ""))
    if ext == ".flac":
        for k, v in add.items():
            t[k] = v
        if img:
            p = Picture()
            p.type, p.mime, p.data = 3, "image/jpeg", img
            m.add_picture(p)
        m.save()
    elif ext == ".m4a":
        for k, v in add.items():
            t[MP4[k]] = [v.encode()] if MP4[k].startswith("----") else [v]
        if img:
            t["covr"] = [MP4Cover(img, MP4Cover.FORMAT_JPEG)]
        m.save()
    else:
        for k, v in add.items():
            t.setall(ID3[k].__name__, [ID3[k](encoding=1, text=[v])])
        if img:
            t.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="", data=img))
        t.update_to_v23()
        m.save(v2_version=3)
    return True


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    apply = "--apply" in sys.argv
    n = sum(process(p, r, f, apply) for p, r, f in tracks(args[0] if args else "") if f)
    print(f"{n} files {'updated' if apply else 'would change (add --apply to change them)'}")
