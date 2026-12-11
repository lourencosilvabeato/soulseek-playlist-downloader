"""
Last-resort fetcher for tracks Soulseek could not provide.

For every track in Exports/*.csv that is still missing from its playlist folder:
  1. SoundCloud (via yt-dlp): use the original file if the uploader enabled downloads,
     otherwise the best stream (usually AAC 160 kbps).
  2. YouTube (via yt-dlp): best AAC (m4a) stream, usually ~128 kbps.
A result is only accepted if artist + title match (same rules as download_playlists.py)
and its length is within 70%-150% of the Spotify length (no previews, no DJ mixes).

These are lower quality than a Soulseek lossless/320 file: every file saved here is listed
in _fallback_log.json and should be replaced when a better copy turns up.

Usage:  py fetch_fallback.py            (all playlists)
        py fetch_fallback.py schranz    (playlists whose name contains "schranz")
"""
import csv, json, shutil, sys, tempfile, time
from pathlib import Path

import yt_dlp
import download_playlists as d

FFMPEG_DIR = d._cfg.get("ffmpeg_dir") or None   # optional, config.json; else ffmpeg on PATH
LOG_FILE   = Path(__file__).with_name("_fallback_log.json")


def _candidates(ydl, query, n=6):
    try:
        info = ydl.extract_info(query, download=False, process=False)
    except Exception as e:
        print(f"           .. search failed: {str(e)[:80]}")
        return []
    return [e for e in (info.get("entries") or []) if e]


def _match(entry, artists, title, want_s):
    name  = f"{entry.get('uploader') or entry.get('channel') or ''}/{entry.get('title') or ''}"
    dur   = entry.get("duration") or 0
    if not d.matches_track(name, artists, title):
        return False
    if want_s and dur and not (0.7 * want_s <= dur <= 1.5 * want_s):
        return False
    # a remix / VIP / edit the Spotify title doesn't mention is a different version
    words = set(d.norm(entry.get("title") or "").split())
    if (words & (d._VERSION_WORDS | {"rmx", "remixed"})) - set(d.norm(title).split()):
        return False
    return True


def _download(url, dest_stem, prefer_original):
    tmp = Path(tempfile.mkdtemp(prefix="fallback_"))
    fmt = ("download/bestaudio[ext=m4a]/bestaudio" if prefer_original
           else "bestaudio[ext=m4a]/bestaudio")
    opts = {"format": fmt, "outtmpl": str(tmp / "track.%(ext)s"), "quiet": True,
            "no_warnings": True, "noplaylist": True, "noprogress": True}
    if FFMPEG_DIR:
        opts["ffmpeg_location"] = FFMPEG_DIR
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
        files = [p for p in tmp.iterdir() if p.is_file()]
        if not files:
            return None, None
        src = files[0]
        dest = Path(str(dest_stem) + src.suffix.lower())   # not with_suffix: names can contain dots
        shutil.move(str(src), dest)
        fmt_id = info.get("format_id", "")
        abr    = info.get("abr") or info.get("tbr") or 0
        return dest, {"format": fmt_id, "abr": round(abr or 0), "ext": src.suffix.lower()}
    except Exception as e:
        print(f"           .. download failed: {str(e)[:100]}")
        return None, None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    log = json.loads(LOG_FILE.read_text(encoding="utf-8")) if LOG_FILE.exists() else {}
    target = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    ydl = yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": "in_playlist"})
    done = {}   # (first, title) -> saved file, so a track missing in 2 playlists is fetched once

    for csv_path in sorted(d.EXPORTS_DIR.glob("*.csv")):
        if target and target not in csv_path.stem.lower():
            continue
        dest_dir = d.OUTPUT_BASE / csv_path.stem
        dest_dir.mkdir(exist_ok=True)
        rows = list(csv.DictReader(open(csv_path, newline="", encoding="utf-8-sig")))
        print(f"\n== {csv_path.stem}")
        for row in rows:
            artists = [a.strip() for a in row.get("Artist Name(s)", "").split(";") if a.strip()]
            title   = row.get("Track Name", "").strip()
            if not artists or not title:
                continue
            first   = artists[0]
            if d.find_downloaded_file(dest_dir, first, title):
                continue
            stem = dest_dir / f"{d.sanitize(first)} - {d.sanitize(title)}"
            if (first, title) in done:
                src = done[(first, title)]
                shutil.copy2(src, Path(str(stem) + src.suffix))
                prev = next((v for k, v in log.items() if k.endswith(f"|{first}|{title}")), {})
                log[f"{csv_path.stem}|{first}|{title}"] = dict(prev, file=str(Path(str(stem) + src.suffix)))
                LOG_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"  COPIED  {first} — {title}")
                continue
            want_s = int(row.get("Duration (ms)") or 0) / 1000
            short  = " ".join(d.title_tokens(title)) or title
            saved  = None
            for site, prefix in (("soundcloud", "scsearch6"), ("youtube", "ytsearch6")):
                q = f"{prefix}:{d.norm(first)} {short}"
                for e in _candidates(ydl, q):
                    if not _match(e, artists, title, want_s):
                        continue
                    url = e.get("url") or e.get("webpage_url")
                    print(f"  {site.upper():<10} {first} — {title}  <- {e.get('title')} ({url})")
                    path, meta = _download(url, stem, prefer_original=(site == "soundcloud"))
                    if path:
                        saved = path
                        log[f"{csv_path.stem}|{first}|{title}"] = dict(meta, site=site, url=url,
                                                                       file=str(path), time=time.time())
                        LOG_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
                        print(f"           -> saved {path.name}  ({meta['ext']} ~{meta['abr']} kbps, {meta['format']})")
                        break
                if saved:
                    break
            if saved:
                done[(first, title)] = saved
            else:
                print(f"  MISSING {first} — {title}")


if __name__ == "__main__":
    main()
