"""Shared helpers for the scripts in this folder."""
import csv
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import download_playlists as d  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

_dir = d._cfg.get("ffmpeg_dir")
FFMPEG = str(Path(_dir) / "ffmpeg") if _dir else "ffmpeg"


def need_ffmpeg():
    if not shutil.which(FFMPEG):
        sys.exit("ffmpeg not found. Install it (winget install Gyan.FFmpeg) or set ffmpeg_dir in config.json.")


def playlists(name=""):
    """CSVs whose playlist folder exists (optionally only a genre, or names containing `name`)."""
    found = [c for c in d.playlist_csvs(name) if d.playlist_dir(c).is_dir()]
    if not found:
        sys.exit(f"No playlist folder with a matching CSV in {d.LIBRARY or d.EXPORTS_DIR}")
    return found


def tracks(name=""):
    """Yield (playlist, csv row, file path or None) for every row of the selected playlists."""
    for c in playlists(name):
        with open(c, newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                first = r["Artist Name(s)"].split(";")[0].strip()
                yield c.stem, r, d.find_downloaded_file(d.playlist_dir(c), first, r["Track Name"].strip())


def audio_md5(path):
    """Hash of the decoded audio, so two files can be proven identical whatever their format or tags."""
    r = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-map", "0:a", "-c:a", "pcm_s24le", "-f", "md5", "-"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError(f"cannot decode {path}")
    return r.stdout
