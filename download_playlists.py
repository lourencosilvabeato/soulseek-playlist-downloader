"""
Soulseek playlist downloader via slskd API.
Downloads best-quality audio for each track in Spotify CSV exports,
organises files into per-playlist folders, verifies downloads,
and writes per-playlist quality reports.

Usage:
    py download_playlists.py                        <- all playlists
    py download_playlists.py "playlist name"        <- one playlist
    py download_playlists.py "genre"                <- one genre folder (with "library" set)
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

# Optional: a folder with one subfolder per genre, each with its own Exports folder:
#   <library>/House/Exports/Deep_House.csv  ->  <library>/House/Deep_House/
LIBRARY      = Path(_cfg["library"]) if _cfg.get("library") else None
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
GOOD_BITRATE  = 256   # anything below this is a last resort

def playlist_csvs(name=""):
    """Playlist CSVs whose name contains `name`; a genre folder's exact name selects all of it."""
    name = name.lower()
    if not LIBRARY:
        return [c for c in sorted(EXPORTS_DIR.glob("*.csv")) if name in c.stem.lower()]
    found = sorted(LIBRARY.glob("*/Exports/*.csv"))
    genre = [c for c in found if c.parent.parent.name.lower() == name]
    return genre or [c for c in found if name in c.stem.lower()]

def playlist_dir(csv_path):
    """Folder the songs of this CSV belong in."""
    return (csv_path.parent.parent if LIBRARY else OUTPUT_BASE) / csv_path.stem

def all_playlist_dirs():
    """Every existing playlist folder, to find songs that were already downloaded."""
    if LIBRARY:
        return [p for c in playlist_csvs() if (p := playlist_dir(c)).is_dir()]
    return [p for p in OUTPUT_BASE.iterdir()
            if p.is_dir() and not p.name.startswith((".", "_")) and p.name != EXPORTS_DIR.name]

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

# slskd occasionally crashes (seen: unhandled ObjectDisposedException in EnqueueAsync).
# Before each track we make sure it is up, logged in to Soulseek, and our token is valid;
# if it is down we relaunch it ourselves instead of marking every remaining track NOT FOUND.
# Optional (config.json): where slskd.exe and its config live, so the script can restart it.
SLSKD_EXE    = Path(_cfg["slskd_exe"]) if _cfg.get("slskd_exe") else None
SLSKD_CONFIG = Path(_cfg["slskd_config"]) if _cfg.get("slskd_config") else None

def _slskd_state():
    """'down', 'unauth', 'offline' (no Soulseek login) or 'ok'."""
    try:
        r = S.get(f"{SLSKD_URL}/api/v0/server", timeout=10)
    except requests.RequestException:
        return "down"
    if r.status_code == 401:
        return "unauth"
    if r.status_code != 200:
        return "down"
    st = r.json()
    return "ok" if (st.get("isLoggedIn") or "LoggedIn" in str(st.get("state", ""))) else "offline"

def _launch_slskd():
    if not SLSKD_EXE or not SLSKD_EXE.exists():
        print(f"           !! slskd is down; set slskd_exe in config.json to let the script restart it")
        return
    import subprocess
    # Launch through "cmd /c start" so slskd is not our child process: stopping or killing
    # this script (or the terminal that runs it) must not take slskd down with it.
    # slskd writes its own log under %LOCALAPPDATA%\slskd\logs.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x01000000   # CREATE_BREAKAWAY_FROM_JOB
    cmd = f'cmd /c start "slskd" /min /d "{SLSKD_EXE.parent.parent}" "{SLSKD_EXE}"'
    if SLSKD_CONFIG:
        cmd += f' --config "{SLSKD_CONFIG}"'
    try:
        subprocess.Popen(cmd, creationflags=flags, close_fds=True)
    except OSError:
        subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
    print(f"           !! slskd was down - relaunched it")

def _kill_slskd():
    import subprocess
    subprocess.run(["taskkill", "/IM", "slskd.exe", "/F"], capture_output=True)
    print(f"           !! killed slskd (stuck offline)")
    time.sleep(5)

def ensure_slskd(max_wait=1200):
    t0, launched, reconnect_tried, killed = time.time(), False, False, False
    announced = False
    while True:
        state = _slskd_state()
        if state == "ok":
            if announced:
                print(f"           .. slskd back online after {int(time.time() - t0)}s")
            return True
        if not announced:
            print(f"           .. slskd not ready ({state}), waiting")
            announced = True
        if state == "unauth":
            try:
                authenticate()
                continue
            except Exception:
                pass
        waited = time.time() - t0
        if state == "down" and not launched and waited >= 30:
            _launch_slskd()
            launched = True
        # Soulseek server connection lost: slskd normally reconnects by itself; if it
        # hangs (seen stuck in "Disconnecting"), ask it to connect, then restart it.
        if state == "offline" and not reconnect_tried and waited >= 90:
            try:
                S.put(f"{SLSKD_URL}/api/v0/server", timeout=15)
                print(f"           .. asked slskd to reconnect to Soulseek")
            except requests.RequestException:
                pass
            reconnect_tried = True
        if state == "offline" and not killed and waited >= 240:
            _kill_slskd()
            killed = True
            launched = False
            t_kill = time.time()
            t0 = t_kill - 30    # so the 'down' branch relaunches immediately
            continue
        if waited > max_wait:
            print(f"           !! slskd still not ready after {max_wait}s (state: {state})")
            return False
        time.sleep(10)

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

    # slskd only returns a search's responses once it has completed (while it is still
    # running /responses is empty), and deleting a search it is still finalizing causes DB
    # errors that destabilise it. So: stop it, wait until it is Completed, read, then delete.
    try:
        st = S.get(f"{SLSKD_URL}/api/v0/searches/{actual_id}", timeout=10).json()
        if "Completed" not in st.get("state", ""):
            S.put(f"{SLSKD_URL}/api/v0/searches/{actual_id}", timeout=10)
            for _ in range(15):
                time.sleep(1)
                st = S.get(f"{SLSKD_URL}/api/v0/searches/{actual_id}", timeout=10).json()
                if "Completed" in st.get("state", ""):
                    break
        time.sleep(1)
    except requests.ConnectionError:
        raise
    except Exception:
        pass
    responses = []
    for _ in range(3):
        resp = S.get(f"{SLSKD_URL}/api/v0/searches/{actual_id}/responses", timeout=15)
        responses = resp.json() if resp.ok else []
        if responses or not st.get("responseCount"):
            break
        time.sleep(2)   # responses are counted but not persisted yet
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
_VERSION_WORDS = {"remix", "edit", "bootleg", "vip", "rework", "remaster", "live", "mashup", "flip", "cover", "instrumental", "acapella", "extended", "radio", "mixed", "rmx"}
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
    base_s = norm(Path(remote_path.replace("\\", "/")).stem).replace(" ", "")
    full_s = norm(remote_path).replace(" ", "")
    spaced = lambda ws: sum(len(w) == 1 for w in ws) >= 3   # "t e s t p r e s s" style names
    if not toks or not (all(w in base for w in toks) or (spaced(toks) and "".join(toks) in base_s)):
        return False
    for a in artists:
        aw = norm(a).split()
        if aw and (all(w in full for w in aw) or (spaced(aw) and "".join(aw) in full_s)):
            # Short titles ("Sounds") also match unrelated tracks ("01 - Sounds of Moog") when the
            # artist is only in the folder name, so then the file name must not add other words.
            if len(toks) <= 2 and not all(w in base for w in aw):
                extra = {w for w in base - set(toks) - set(aw) - _NOISE_WORDS if not w.isdigit()}
                if extra:
                    continue
            return True
    return False

_NOISE_WORDS = {"original", "mix", "extended", "short", "radio", "club", "edit", "version", "remaster",
                "remastered", "feat", "ft", "the", "a", "and", "track", "dub", "bonus", "master"}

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
            if length and want_s and length < 0.7 * want_s:
                continue  # clip / preview
            if length and want_s and length > 2.5 * want_s:
                continue  # DJ mix / full album / different track
            if not length and want_s and size:
                lossless_f = Path(fname).suffix.lower() in LOSSLESS_EXTS
                if size > want_s * (1_200_000 if lossless_f else 60_000):
                    continue  # far too big for this track's length, even at 24-bit/192 kHz or 320 kbps
            dur_ok   = 1 if (length and want_s and abs(length - want_s) <= 8) else 0
            extra_v  = (set(norm(Path(fname.replace("\\", "/")).stem).split()) & _VERSION_WORDS) - t_words
            clean    = 0 if extra_v else 1
            if extra_v and length and want_s and abs(length - want_s) > 20:
                continue  # a remix/mashup/edit of the track, not the version in the playlist
            lossless = 1 if Path(fname).suffix.lower() in LOSSLESS_EXTS else 0
            good     = 1 if (lossless or int(bitrate or 0) >= GOOD_BITRATE) else 0
            queue    = int(resp.get("queueLength") or 0)
            speed    = int(resp.get("uploadSpeed") or 0)
            # right version first, then: 256+ quality > free slot > lossless > short queue > bitrate/size > speed
            # (files between MIN_BITRATE and GOOD_BITRATE are only used when no 256+ copy exists)
            cands.append(((dur_ok, clean, good, free, lossless, -min(queue, 50), q, speed), {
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

SLOW_ABORT_AFTER = 12 * 60   # give up on a source projected to take longer than this...

def wait_for_download(username, remote_filename, transfer_id=None, can_skip_slow=False):
    """Poll until transfer succeeds, fails, or times out. Returns local path or None.
    can_skip_slow: another source is available, so abandon this one if it is very slow."""
    start         = time.time()
    first_byte_t  = None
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
        if transferred > 0 and first_byte_t is None:
            first_byte_t = now
        # ...but only when another source is waiting, and once we've measured for 60 s
        if can_skip_slow and first_byte_t and now - first_byte_t > 60 and transferred < total:
            rate = transferred / max(now - first_byte_t, 1)
            if (now - first_byte_t) + (total - transferred) / max(rate, 1) > SLOW_ABORT_AFTER:
                print(f"\r           -> too slow ({rate/1024:.0f} KB/s), trying next source" + " " * 20)
                break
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
# Recently missed tracks are remembered so a restart doesn't re-search them right away.
# Set RETRY_MISSES_AFTER = 0 (or delete .recent_misses.json) to retry everything.
MISSES_FILE        = Path(__file__).with_name(".recent_misses.json")
RETRY_MISSES_AFTER = 6 * 3600
try:
    _MISSES = json.loads(MISSES_FILE.read_text(encoding="utf-8"))
except Exception:
    _MISSES = {}

def _record_miss(key):
    _MISSES[key] = time.time()
    try:
        MISSES_FILE.write_text(json.dumps(_MISSES, ensure_ascii=False, indent=0), encoding="utf-8")
    except Exception:
        pass

def process_playlist(csv_path):
    t0            = time.time()
    playlist_name = csv_path.stem
    dest_dir      = playlist_dir(csv_path)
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

        # Same track already downloaded for another playlist: copy it instead of re-downloading
        copied = False
        for other in all_playlist_dirs():
            if other != dest_dir:
                src = find_downloaded_file(other, first_art, title)
                if src and src.suffix.lower() in ALL_AUDIO:
                    shutil.copy2(src, dest_dir / src.name)
                    quality_counts[quality_label(src.suffix, 0)] += 1
                    print(f"  [{i:>3}/{len(tracks)}] COPIED  {first_art} — {title}  (from {other.name})")
                    copied = True
                    break
        if copied:
            continue

        # Skip tracks that were searched and missed recently (saves ~45 min per restart)
        miss_key = f"{playlist_name}|{first_art}|{title}"
        track_suffix = f"|{first_art}|{title}"      # a miss in any playlist counts
        last_miss = max([v for k, v in _MISSES.items() if k.endswith(track_suffix)], default=0)
        if time.time() - last_miss < RETRY_MISSES_AFTER:
            print(f"  [{i:>3}/{len(tracks)}] RECENT-MISS  {first_art} — {title}")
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

        ensure_slskd()
        print(f"  [{i:>3}/{len(tracks)}] SEARCH  {query}")
        cands = []
        # Some multi-word searches return nothing on Soulseek, so fall back to broader
        # queries; matches_track() still requires both artist and title in the result.
        queries = [f"{first_art} {short_title}", f"{norm(first_art)} {short_title}", short_title]
        main_title = " ".join(title_tokens(re.split(r" - |\(|\[", title)[0])) or short_title
        queries += [f"{norm(first_art)} {main_title}"]
        queries += [a for a in artists] + [norm(a) for a in artists]
        queries += [norm(a).replace(" ", "") for a in artists if sum(len(w) == 1 for w in norm(a).split()) >= 3]
        uniq = {}
        for x in queries:
            if x.strip():
                uniq.setdefault(x.lower(), x)   # Soulseek search is case-insensitive
        for qi, q in enumerate(uniq.values()):
            if qi:
                print(f"           .. retry search: {q}")
            limit = 100 if q in artists or q in [norm(a) for a in artists] else 25
            for attempt in range(2):
                try:
                    cands = pick_candidates(search_tracks(q, response_limit=limit), artists, title, dur_ms)
                    break
                except requests.ConnectionError as e:
                    print(f"           -> slskd unreachable, waiting for it ({type(e).__name__})")
                    ensure_slskd()
                except Exception as e:
                    print(f"           -> search error: {e}")
                    break
            if cands:
                break

        if not cands:
            print(f"           -> NOT FOUND")
            _record_miss(miss_key)
            continue

        saved = False
        for best in cands:
            fmt = quality_label(best["ext"], best["bitrate"])
            mb  = f" {best['size']//1_000_000}MB" if best["size"] else ""
            print(f"           -> {fmt}{mb}  from {best['username']}  [{Path(best['filename'].replace(chr(92), '/')).name}]")
            try:
                transfer_id = start_download(best["username"], best["filename"], best["size"])
                more  = best is not cands[-1]
                local = wait_for_download(best["username"], best["filename"], transfer_id, can_skip_slow=more)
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
            _record_miss(miss_key)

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
    if _slskd_state() == "down":
        ensure_slskd()      # starts slskd if it isn't running
    authenticate()
    print(f"Connected to slskd at {SLSKD_URL}\n")

    target    = sys.argv[1] if len(sys.argv) > 1 else ""
    csv_files = playlist_csvs(target)
    if not csv_files:
        print(f"No playlist matching '{target}' in {LIBRARY or EXPORTS_DIR}")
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
