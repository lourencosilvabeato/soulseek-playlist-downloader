"""
Soulseek playlist downloader via slskd API.
Downloads best-quality audio for each track in Spotify CSV exports,
organises files into per-playlist folders, verifies downloads,
and writes per-playlist quality reports.

Usage:
    py download_playlists.py                        <- all playlists
    py download_playlists.py "playlist name"        <- one playlist
"""

import csv
import json
import os
import re
import shutil
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
# Local settings live in config.json next to this script (not in git; copy
# config.example.json to start). Folders default to this script's folder.
BASE_DIR    = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"

def _load_config():
    if not CONFIG_FILE.exists():
        return {}
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)

_cfg = _load_config()

SLSKD_URL   = _cfg.get("slskd_url", "http://localhost:5030")
SLSKD_USER  = _cfg.get("slskd_user", "slskd")
SLSKD_PASS  = os.environ.get("SLSKD_PASS") or _cfg.get("slskd_pass", "")

OUTPUT_BASE  = Path(_cfg.get("output_base") or BASE_DIR)
EXPORTS_DIR  = Path(_cfg.get("exports_dir") or OUTPUT_BASE / "Exports")
STAGING_DIR  = Path(_cfg.get("staging_dir") or OUTPUT_BASE / ".staging")
REPORTS_DIR  = OUTPUT_BASE  # reports go in the base dir

SEARCH_WAIT      = 15    # seconds to let search accumulate
DOWNLOAD_TIMEOUT = 900   # hard cap per download attempt (while it keeps progressing)
QUEUE_TIMEOUT    = 90    # give up on a source if it hasn't started sending after this
STALL_TIMEOUT    = 90    # give up if a started download stops progressing this long

LOSSLESS_EXTS = {".flac", ".wav", ".aiff", ".ape", ".wv", ".alac"}
LOSSY_EXTS    = {".mp3", ".ogg", ".opus", ".m4a", ".aac"}
ALL_AUDIO     = LOSSLESS_EXTS | LOSSY_EXTS
MIN_BITRATE   = 128

# ---------------------------------------------------------------------------
# HTTP session
# ---------------------------------------------------------------------------
S = requests.Session()

def authenticate():
    if not SLSKD_PASS:
        sys.exit(f"No slskd password set. Copy config.example.json to {CONFIG_FILE.name} "
                 "and fill in slskd_pass (or set the SLSKD_PASS environment variable).")
    r = S.post(f"{SLSKD_URL}/api/v0/session",
               json={"username": SLSKD_USER, "password": SLSKD_PASS}, timeout=10)
    r.raise_for_status()
    S.headers["Authorization"] = f"Bearer {r.json()['token']}"

# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
def search_tracks(query, response_limit=25):
    sid = str(uuid.uuid4())
    payload = {
        "id": sid,
        "searchText": query,
        "fileLimit": 5000,
        "responseLimit": response_limit,
        "filterResponses": True,
        "minimumResponseFileCount": 1,
    }
    r = S.post(f"{SLSKD_URL}/api/v0/searches", json=payload, timeout=10)
    r.raise_for_status()
    actual_id = r.json()["id"]

    deadline = time.time() + SEARCH_WAIT
    while time.time() < deadline:
        time.sleep(3)
        st = S.get(f"{SLSKD_URL}/api/v0/searches/{actual_id}", timeout=10).json()
        if "Completed" in st.get("state", "") or st.get("responseCount", 0) >= response_limit:
            break

    resp = S.get(f"{SLSKD_URL}/api/v0/searches/{actual_id}/responses", timeout=15)
    responses = resp.json() if resp.ok else []
    try:
        S.delete(f"{SLSKD_URL}/api/v0/searches/{actual_id}", timeout=5)
    except Exception:
        pass
    return responses

# ---------------------------------------------------------------------------
# Quality scoring & categorisation
# ---------------------------------------------------------------------------
def score_file(filename, bitrate, size):
    ext = Path(filename).suffix.lower()
    bitrate = int(bitrate or 0)
    size    = int(size or 0)
    if ext in LOSSLESS_EXTS:
        return 1_000_000 + size
    if ext in LOSSY_EXTS:
        if bitrate < MIN_BITRATE:
            return -1
        return bitrate * 1000 + size // 100_000
    return -1

def quality_label(ext, bitrate):
    ext     = ext.lower().lstrip(".")
    bitrate = int(bitrate or 0)
    if ext in ("flac", "wav", "aiff", "ape", "wv", "alac"):
        return ext.upper()
    if ext == "mp3":
        if bitrate >= 310: return "MP3 320"
        if bitrate >= 240: return "MP3 256"
        if bitrate >= 180: return "MP3 192"
        if bitrate >= 110: return "MP3 128"
        return f"MP3 {bitrate}" if bitrate else "MP3"
    if ext in ("ogg", "opus"):
        return f"OGG/OPUS {bitrate}" if bitrate else "OGG/OPUS"
    if ext in ("m4a", "aac"):
        return f"AAC {bitrate}" if bitrate else "AAC"
    return ext.upper() if ext else "UNKNOWN"

import unicodedata

_CHAR_MAP = str.maketrans({"ø": "o", "Ø": "o", "æ": "ae", "ß": "ss", "đ": "d", "ł": "l", "&": " and "})
_VERSION_WORDS = {"remix", "edit", "bootleg", "vip", "rework", "remaster", "live", "mashup", "flip", "cover", "instrumental", "acapella", "extended", "radio"}
_STRIP_PHRASES = [r"original mix", r"extended mix", r"radio edit", r"radio mix", r"short mix", r"club mix",
                  r"original version", r"remastered?( \d{4})?"]
_FEAT_RE = re.compile(r"[\(\[]?\s*\b(feat|ft|featuring)\b\.?[^\)\]]*[\)\]]?", re.I)

def norm(s):
    s = (s or "").translate(_CHAR_MAP)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())

def title_tokens(title):
    t = norm(_FEAT_RE.sub(" ", title or ""))   # featured artists are often missing from file names
    for p in _STRIP_PHRASES:
        t = re.sub(rf"\b{p}\b", " ", t)
    return [w for w in t.split() if w not in ("feat", "ft", "with", "the", "a")]

def matches_track(remote_path, artists, title):
    """Basename must contain every title word; full path must contain some artist's words."""
    base  = set(norm(Path(remote_path.replace("\\", "/")).stem).split())
    full  = set(norm(remote_path).split())
    toks  = title_tokens(title)
    if not toks or not all(w in base for w in toks):
        return False
    for a in artists:
        aw = norm(a).split()
        if aw and all(w in full for w in aw):
            return True
    return False

def pick_candidates(responses, artists, title, duration_ms, limit=4):
    """Return up to `limit` matching files, best first."""
    want_s  = (duration_ms or 0) / 1000
    t_words = set(norm(title).split())
    cands = []
    for resp in responses:
        username = resp.get("username", "")
        if not username:
            continue
        free = 1 if resp.get("hasFreeUploadSlot") else 0
        for f in resp.get("files", []):
            if f.get("isLocked"):
                continue
            fname   = f.get("filename", "")
            bitrate = f.get("bitRate", 0)
            size    = f.get("size", 0)
            q = score_file(fname, bitrate, size)
            if q < 0 or not matches_track(fname, artists, title):
                continue
            length = f.get("length") or 0
            if length and want_s and length < 0.5 * want_s:
                continue  # clip / preview
            dur_ok   = 1 if (length and want_s and abs(length - want_s) <= 8) else 0
            extra_v  = (set(norm(Path(fname.replace("\\", "/")).stem).split()) & _VERSION_WORDS) - t_words
            clean    = 0 if extra_v else 1
            lossless = 1 if Path(fname).suffix.lower() in LOSSLESS_EXTS else 0
            queue    = int(resp.get("queueLength") or 0)
            speed    = int(resp.get("uploadSpeed") or 0)
            # right version first, then: free slot > lossless > short queue > bitrate/size > speed
            cands.append(((dur_ok, clean, free, lossless, -min(queue, 50), q, speed), {
                "username": username, "filename": fname, "size": size,
                "bitrate": bitrate, "ext": Path(fname).suffix.lower(),
            }))
    cands.sort(key=lambda x: x[0], reverse=True)
    out, seen_users = [], set()
    for _, c in cands:
        if c["username"] in seen_users:
            continue
        seen_users.add(c["username"])
        out.append(c)
        if len(out) >= limit:
            break
    return out

# ---------------------------------------------------------------------------
# Download & monitor
# ---------------------------------------------------------------------------
def start_download(username, filename, size):
    """Queue a download; return the slskd transfer ID for reliable polling."""
    enc = requests.utils.quote(username, safe="")
    # A 500 here is usually the Soulseek server timing out on the peer-address lookup
    # (a transient hiccup), so retry a couple of times before giving up on this source.
    for attempt in range(3):
        r = S.post(f"{SLSKD_URL}/api/v0/transfers/downloads/{enc}",
                   json=[{"filename": filename, "size": size}], timeout=30)
        if r.status_code < 500 or attempt == 2:
            break
        print(f"           .. enqueue error {r.status_code}, retrying ({attempt + 1}/2)")
        time.sleep(8)
    r.raise_for_status()
    enqueued = r.json().get("enqueued", [])
    return enqueued[0]["id"] if enqueued else None

def _find_transfer(username, transfer_id, remote_filename):
    """Return the transfer dict, matching first by ID then by filename."""
    enc         = requests.utils.quote(username, safe="")
    remote_base = Path(remote_filename).name.lower()
    try:
        data = S.get(f"{SLSKD_URL}/api/v0/transfers/downloads/{enc}", timeout=10).json()
    except Exception:
        return None
    if isinstance(data, dict):      # per-user endpoint returns a single object
        data = [data]
    if not isinstance(data, list):
        return None
    for entry in data:
        for d in entry.get("directories", []):
            for f in d.get("files", []):
                if (transfer_id and f.get("id") == transfer_id) or \
                   Path(f.get("filename", "")).name.lower() == remote_base:
                    return f
    return None

def _scan_for_file(remote_filename):
    """Scan staging dir for a completed file matching remote_filename; waits for write to settle."""
    rp          = Path(remote_filename.replace("\\", "/"))
    remote_base = rp.name.lower()
    # slskd appends _<digits> when a file with the same name already exists
    dup_re      = re.compile(re.escape(rp.stem.lower()) + r"(_\d+)?" + re.escape(rp.suffix.lower()) + "$")
    for attempt in range(5):
        try:
            for found in STAGING_DIR.rglob("*"):
                if found.is_file() and (found.name.lower() == remote_base or dup_re.match(found.name.lower())):
                    s1 = found.stat().st_size
                    time.sleep(1)
                    if found.exists() and found.stat().st_size == s1 and s1 > 0:
                        return str(found)
        except Exception:
            pass
        time.sleep(2)
    return None

def wait_for_download(username, remote_filename, transfer_id=None):
    """Poll until transfer succeeds, fails, or times out. Returns local path or None."""
    start         = time.time()
    deadline      = start + DOWNLOAD_TIMEOUT
    last_bytes    = 0
    last_progress = start
    t             = None

    while time.time() < deadline:
        time.sleep(4)
        t = _find_transfer(username, transfer_id, remote_filename)
        if t is None:
            if time.time() - start > QUEUE_TIMEOUT:
                break
            continue

        state = t.get("state", "")

        if "Succeeded" in state:
            local = t.get("localFilename") or t.get("localPath") or ""
            if local and Path(local).exists():
                return local
            return _scan_for_file(remote_filename)

        if state.startswith("Completed") or any(x in state for x in ("Errored", "Cancelled", "TimedOut", "Rejected", "Failed", "Aborted")):
            print(f"\r           -> {state}" + " " * 30)
            return None

        transferred = t.get("bytesTransferred", 0) or 0
        total       = t.get("size", 1) or 1
        now         = time.time()
        if transferred > last_bytes:
            last_bytes, last_progress = transferred, now
        if transferred == 0 and now - start > QUEUE_TIMEOUT:
            print(f"\r           -> still '{state}' after {QUEUE_TIMEOUT}s, giving up" + " " * 20)
            break
        if transferred > 0 and now - last_progress > STALL_TIMEOUT:
            print(f"\r           -> stalled for {STALL_TIMEOUT}s, giving up" + " " * 20)
            break
        pct = int(100 * transferred / total)
        print(f"\r           -> {pct:3d}%  {transferred//1024:>7} KB / {total//1024:>7} KB  ", end="", flush=True)

    cancel_download(username, (t or {}).get("id") or transfer_id)
    return None

def cancel_download(username, transfer_id):
    """Cancel and remove a transfer so it doesn't finish later and clutter staging."""
    if not transfer_id:
        return
    enc = requests.utils.quote(username, safe="")
    try:
        S.delete(f"{SLSKD_URL}/api/v0/transfers/downloads/{enc}/{transfer_id}", params={"remove": "true"}, timeout=10)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def sanitize(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()

def find_downloaded_file(dest_dir, artist, title):
    """Return the Path of the downloaded file (any audio ext) or None."""
    stem = f"{sanitize(artist)} - {sanitize(title)}".lower()
    for f in dest_dir.iterdir():
        if f.suffix.lower() in ALL_AUDIO and f.stem.lower() == stem:
            return f
    return None

# ---------------------------------------------------------------------------
# Post-playlist verification
# ---------------------------------------------------------------------------
def verify_playlist(csv_path, dest_dir, downloaded_meta):
    """
    Compare the CSV track list against what's on disk.
    Returns (present, missing) lists.
    """
    present = []
    missing = []

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        tracks = list(csv.DictReader(f))

    for row in tracks:
        artist = row.get("Artist Name(s)", "").split(";")[0].strip()
        title  = row.get("Track Name", "").strip()
        f      = find_downloaded_file(dest_dir, artist, title)
        if f:
            present.append({"artist": artist, "title": title, "file": f.name, "size": f.stat().st_size})
        else:
            missing.append({"artist": artist, "title": title})

    return present, missing

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def write_report(playlist_name, dest_dir, present, missing, quality_counts, duration_s):
    total_csv      = len(present) + len(missing)
    total_ok       = len(present)
    total_missing  = len(missing)
    pct            = round(100 * total_ok / total_csv) if total_csv else 0
    total_mb       = sum(p["size"] for p in present) / 1_000_000

    lines = []
    lines.append("=" * 62)
    lines.append(f"  DOWNLOAD REPORT  —  {playlist_name}")
    lines.append("=" * 62)
    lines.append(f"  Tracks in playlist : {total_csv}")
    lines.append(f"  Downloaded         : {total_ok}  ({pct}%)")
    lines.append(f"  Not found / missed : {total_missing}")
    lines.append(f"  Total size         : {total_mb:.1f} MB")
    h, m = divmod(int(duration_s), 3600)
    mm, ss = divmod(m, 60)
    lines.append(f"  Time taken         : {h}h {mm:02d}m {ss:02d}s")
    lines.append("")
    lines.append("  QUALITY BREAKDOWN")
    lines.append("  " + "-" * 40)
    for label, count in sorted(quality_counts.items(), key=lambda x: -x[1]):
        lines.append(f"  {label:<20} {count:>4} tracks")
    lines.append("")

    if missing:
        lines.append("  NOT FOUND / MISSING")
        lines.append("  " + "-" * 40)
        for m in missing:
            lines.append(f"  {m['artist']} — {m['title']}")
        lines.append("")

    lines.append("=" * 62)
    report_text = "\n".join(lines)

    report_path = dest_dir / "_report.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_text)

    return report_text

# ---------------------------------------------------------------------------
# Playlist processing
# ---------------------------------------------------------------------------
def process_playlist(csv_path):
    t0            = time.time()
    playlist_name = csv_path.stem
    dest_dir      = OUTPUT_BASE / playlist_name
    dest_dir.mkdir(parents=True, exist_ok=True)

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        tracks = list(csv.DictReader(f))

    print(f"\n{'='*62}")
    print(f"  PLAYLIST : {playlist_name}")
    print(f"  TRACKS   : {len(tracks)}")
    print(f"{'='*62}")

    quality_counts = Counter()

    for i, row in enumerate(tracks, 1):
        artists_raw = row.get("Artist Name(s)", "")
        title       = row.get("Track Name", "").strip()
        first_art   = artists_raw.split(";")[0].strip()
        query       = f"{first_art} {title}"

        # Skip already present
        if find_downloaded_file(dest_dir, first_art, title):
            print(f"  [{i:>3}/{len(tracks)}] SKIP  {first_art} — {title}")
            # Count it toward quality by reading the existing file's extension
            existing = find_downloaded_file(dest_dir, first_art, title)
            quality_counts[quality_label(existing.suffix, 0)] += 1
            continue

        artists  = [a.strip() for a in artists_raw.split(";") if a.strip()]
        try:
            dur_ms = int(row.get("Duration (ms)") or 0)
        except ValueError:
            dur_ms = 0
        short_title = " ".join(title_tokens(title)) or title

        # Reuse a matching file already sitting in staging (e.g. from an earlier run)
        staged = [p for p in STAGING_DIR.rglob("*")
                  if p.is_file() and score_file(p.name, 320, p.stat().st_size) >= 0
                  and matches_track(str(p.relative_to(STAGING_DIR)), artists, title)]
        if staged:
            staged.sort(key=lambda p: score_file(p.name, 320, p.stat().st_size), reverse=True)
            src = staged[0]
            dest_name = f"{sanitize(first_art)} - {sanitize(title)}{src.suffix.lower()}"
            shutil.move(str(src), dest_dir / dest_name)
            quality_counts[quality_label(src.suffix, 0)] += 1
            print(f"  [{i:>3}/{len(tracks)}] STAGED  {first_art} — {title}  -> {dest_name}")
            continue

        print(f"  [{i:>3}/{len(tracks)}] SEARCH  {query}")
        cands = []
        # Some multi-word searches return nothing on Soulseek, so fall back to broader
        # queries; matches_track() still requires both artist and title in the result.
        queries = [f"{first_art} {short_title}", f"{norm(first_art)} {short_title}", short_title]
        queries += [a for a in artists] + [norm(a) for a in artists]
        uniq = {}
        for x in queries:
            if x.strip():
                uniq.setdefault(x.lower(), x)   # Soulseek search is case-insensitive
        for qi, q in enumerate(uniq.values()):
            if qi:
                print(f"           .. retry search: {q}")
            try:
                limit = 100 if q in artists or q in [norm(a) for a in artists] else 25
                cands = pick_candidates(search_tracks(q, response_limit=limit), artists, title, dur_ms)
            except Exception as e:
                print(f"           -> search error: {e}")
            if cands:
                break

        if not cands:
            print(f"           -> NOT FOUND")
            continue

        saved = False
        for best in cands:
            fmt = quality_label(best["ext"], best["bitrate"])
            mb  = f" {best['size']//1_000_000}MB" if best["size"] else ""
            print(f"           -> {fmt}{mb}  from {best['username']}  [{Path(best['filename'].replace(chr(92), '/')).name}]")
            try:
                transfer_id = start_download(best["username"], best["filename"], best["size"])
                local = wait_for_download(best["username"], best["filename"], transfer_id)
                print()
                if local and Path(local).exists():
                    dest_name = f"{sanitize(first_art)} - {sanitize(title)}{best['ext']}"
                    dest_file = dest_dir / dest_name
                    shutil.move(local, dest_file)
                    quality_counts[quality_label(best["ext"], best["bitrate"])] += 1
                    size_kb = dest_file.stat().st_size // 1024
                    print(f"           -> Saved: {dest_name}  ({size_kb} KB)")
                    saved = True
                    break
                print(f"           -> failed, trying next source")
            except Exception as e:
                print(f"\n           -> ERROR: {e}")
        if not saved:
            print(f"           -> DOWNLOAD FAILED")

        time.sleep(1)

    # -- Verify --
    print(f"\n  Verifying downloads...")
    present, missing = verify_playlist(csv_path, dest_dir, quality_counts)
    print(f"  Present : {len(present)} / {len(present) + len(missing)}")
    if missing:
        print(f"  Missing : {len(missing)} track(s)")
        for m in missing[:10]:
            print(f"    - {m['artist']} — {m['title']}")
        if len(missing) > 10:
            print(f"    ... and {len(missing)-10} more (see report)")

    # -- Report --
    duration = time.time() - t0
    report   = write_report(playlist_name, dest_dir, present, missing, quality_counts, duration)
    print(f"\n{report}")

    return {"playlist": playlist_name, "present": len(present),
            "missing": len(missing), "quality": dict(quality_counts),
            "duration": duration}

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    print("Connecting to slskd...")
    authenticate()
    print(f"Connected to slskd at {SLSKD_URL}\n")

    if len(sys.argv) > 1:
        target    = sys.argv[1]
        csv_files = [p for p in EXPORTS_DIR.glob("*.csv") if target.lower() in p.stem.lower()]
        if not csv_files:
            print(f"No playlist matching '{target}' in {EXPORTS_DIR}")
            sys.exit(1)
    else:
        csv_files = sorted(EXPORTS_DIR.glob("*.csv"))

    if not csv_files:
        print(f"No CSV files found in {EXPORTS_DIR}")
        sys.exit(1)

    all_results = []
    for csv_path in csv_files:
        result = process_playlist(csv_path)
        all_results.append(result)

    # -- Master summary --
    print(f"\n{'='*62}")
    print(f"  MASTER SUMMARY")
    print(f"{'='*62}")
    for r in all_results:
        total = r["present"] + r["missing"]
        pct   = round(100 * r["present"] / total) if total else 0
        print(f"  {r['playlist']:<35}  {r['present']:>3}/{total}  ({pct}%)")
    print(f"{'='*62}")

    # Persist master summary
    summary_path = OUTPUT_BASE / "_master_report.txt"
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("SOULSEEK DOWNLOAD MASTER REPORT\n\n")
        for r in all_results:
            total = r["present"] + r["missing"]
            pct   = round(100 * r["present"] / total) if total else 0
            f.write(f"{r['playlist']}\n")
            f.write(f"  Downloaded : {r['present']} / {total}  ({pct}%)\n")
            f.write(f"  Quality    : {', '.join(f'{v}x {k}' for k,v in sorted(r['quality'].items(), key=lambda x:-x[1]))}\n\n")
    print(f"\n  Master report saved to: {summary_path}")

if __name__ == "__main__":
    main()
