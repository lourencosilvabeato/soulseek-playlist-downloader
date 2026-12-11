# Soulseek Playlist Downloader

Downloads every track from exported Spotify playlists through Soulseek (via **slskd**), picks the best available quality, and organises the files into one folder per playlist.

Script: `download_playlists.py`

---

## Folder layout

The repo folder is also the working folder. Only the files marked *(git)* are tracked; everything else is ignored by `.gitignore`.

```
Techno\
├── download_playlists.py     <- the script (git)
├── fetch_fallback.py         <- last resort: SoundCloud/YouTube for what Soulseek lacks (git)
├── tools\                    <- check, convert and tag the downloads (git)
├── requirements.txt          <- Python packages (git)
├── config.example.json       <- settings template (git)
├── config.json               <- your settings, incl. slskd password (local only)
├── README.md / CLAUDE.md     <- docs (git)
├── Exports\                  <- put playlist CSVs here (one CSV = one playlist)
├── <playlist name>\          <- downloaded tracks + _report.txt (created automatically)
├── _master_report.txt        <- summary of the last run
├── _fallback_log.json        <- tracks fetched by fetch_fallback.py (lower quality, replace later)
├── .recent_misses.json       <- tracks missed recently (skipped for 6 h)
├── download_log.txt          <- full log (when run with logging, see below)
├── .staging\                 <- slskd's finished-downloads folder (temporary)
└── .incomplete\              <- slskd's in-progress folder (temporary)
```

---

## First-time setup

0. **Get the repo** (it is private, so Git asks you to sign in to GitHub once): `git clone https://github.com/lourencosilvabeato/soulseek-playlist-downloader.git Techno`
1. **Python 3** (`winget install --id Python.Python.3.12 -e`), then in this folder: `py -m pip install -r requirements.txt`. For `fetch_fallback.py` and `tools\`, also ffmpeg: `winget install Gyan.FFmpeg`.
2. **slskd** running locally at `http://localhost:5030`, logged in to Soulseek.
   In the slskd config, set the **downloads** folder to `<this folder>\.staging` and the **incomplete** folder to `<this folder>\.incomplete`. The script looks for finished files in `.staging` and moves them into the playlist folder.
3. **Copy `config.example.json` to `config.json`** and fill in `slskd_pass` (the slskd web UI password). Leave the folder fields empty to use this folder. Alternatively set the `SLSKD_PASS` environment variable.

Quick check that slskd is up: open http://localhost:5030 in a browser and confirm it shows *Connected / Logged in*.

---

## Adding new playlists (the usual workflow)

1. **Export the playlist from Spotify as CSV** with Exportify (or any exporter that produces the same columns).
   The script needs these columns: `Track Name`, `Artist Name(s)` (artists separated by `;`) and `Duration (ms)`.
2. **Save the CSV in `Exports\`.** The file name becomes the folder name, e.g.
   `Exports\schranzzzzzzz.csv` -> `schranzzzzzzz\`.
3. **Make sure slskd is running.**
4. **Run only the new playlist** (faster than re-checking all of them):

   ```powershell
   cd C:\Users\loure\Music\DJ\Techno
   py download_playlists.py "schranz"
   ```

   The argument is a case-insensitive part of the CSV name. Every CSV whose name contains it gets processed.

5. Check `<playlist>\_report.txt` for what was downloaded and what is missing.

### Other ways to run it

| Command | What it does |
|---|---|
| `py download_playlists.py` | Processes **every** CSV in `Exports\` |
| `py download_playlists.py "name"` | Only the playlists whose CSV name contains `name` |

To save a log as well (useful for long runs):

```powershell
$env:PYTHONIOENCODING="utf-8"; py download_playlists.py *> download_log.txt
```

> Use `py`, not `python`. On this PC, `python` opens the Microsoft Store shortcut instead of Python.

### Re-running / updating a playlist

It's safe to re-run as often as you like. Tracks already in the playlist folder are **skipped**, so a re-run only tries the missing ones. Matching files left in `.staging` from an earlier run are reused instead of downloaded again. If you added songs to a Spotify playlist, export it again, overwrite the old CSV and run that playlist.

---

## How it picks a file

For each track, in order:

1. **Already in the playlist folder?** Skipped.
2. **Already downloaded for another playlist?** Copied from there (no new download).
3. **Matching file left in `.staging`?** Reused.
4. **Missed in the last 6 hours (in any playlist)?** Skipped for now (`RECENT-MISS`), so restarts don't spend ~1 min re-searching every known miss. Delete `.recent_misses.json` to retry them all immediately.
5. **Search Soulseek**, from narrow to broad, stopping at the first search that gives a usable match:
   `"<first artist> <title>"` → normalised artist + title → title alone → normalised artist + main title (the part before ` - ` / `(`) → each artist alone (100 results). Each search runs up to 15 s, is then stopped, and its results are read only once slskd has finished it.

**Which files count as a match:**

- The file name contains every word of the title ("Original Mix", "Extended/Radio/Short/Club Mix", "feat. …", "remastered" are ignored), and the path contains all words of one of the artists. Accents and characters like `Ø`, `ß`, `&` are normalised; spaced-out names such as `t e s t p r e s s` also match `testpress`.
- For short titles (1–2 words) where the artist is only in the folder name, the file name may not add other words (stops "Sounds" matching "Sounds of Moog").
- Rejected: locked files, lossy files under 128 kbps, files shorter than 70% or longer than 2.5× the Spotify length, files far too big for the track's length, and remixes/edits/mashups/"mixed" (DJ-mix compilation) versions that are more than 20 s off the Spotify length.

**How matches are ranked:**

1. Length within ±8 s of the Spotify version
2. No extra "remix / edit / bootleg / VIP / mixed…" in the name unless the Spotify title has it
3. Quality 256 kbps or better (lossless or MP3/AAC ≥ 256). A 128–255 kbps file is only used when no 256+ copy exists
4. The uploader has a free upload slot (starts sooner)
5. Lossless (FLAC/WAV/AIFF…) over lossy
6. Shorter uploader queue
7. Bitrate / size
8. Upload speed

**Downloading:** up to 4 different uploaders are tried, one after another. A source is dropped (and its transfer cancelled in slskd) if it:

- hasn't started sending after **90 s** (`QUEUE_TIMEOUT`),
- stops progressing for **90 s** (`STALL_TIMEOUT`),
- would take longer than **12 minutes** at its current speed while another source is still available (`SLOW_ABORT_AFTER`),
- or runs past **15 minutes** in total (`DOWNLOAD_TIMEOUT`).

If adding a download fails with a Soulseek server error (HTTP 500), it is retried twice.

**If slskd itself has problems** (this happened several times on the first big run): before every track the script checks that slskd is up and logged in to Soulseek. If the Soulseek connection is lost it waits; after 90 s it asks slskd to reconnect, after 4 minutes it kills and restarts slskd; if slskd crashed, it restarts it after 30 s. Restarting needs `slskd_exe` (and `slskd_config`) in `config.json`; slskd is started as an independent process, so stopping the script never stops slskd.

Files are saved as `<First Artist> - <Track Name>.<ext>`.

### Last resort: `fetch_fallback.py`

For tracks Soulseek doesn't have at all:

```powershell
py fetch_fallback.py            # all playlists
py fetch_fallback.py "schranz"  # only matching playlists
```

For every track still missing it searches **SoundCloud**, then **YouTube** (via `yt-dlp`), using the same artist/title matching and a 70%–150% length check. On SoundCloud it takes the original upload if the artist enabled direct downloads; otherwise, like on YouTube, it gets the streaming version, which is **lossy, about 128–160 kbps AAC (`.m4a`)**. Every file it saves is listed in `_fallback_log.json`; replace these when a better copy turns up (delete the file and run `download_playlists.py` again). "Free download" links behind a follow/e-mail gate (Hypeddit etc.) can't be automated: grab those by hand for full quality.

Needs the packages in `requirements.txt` and ffmpeg (`winget install Gyan.FFmpeg`; set `ffmpeg_dir` in `config.json` if it isn't on PATH).

---

## After downloading: `tools\`

All of them take an optional part of a playlist name, like the main script. Run them in this order:

| Command | What it does |
|---|---|
| `py tools\status.py` | Counts present, missing and low-quality songs per playlist |
| `py tools\check_songs.py` | Compares the sound of every file with Spotify's preview clip and lists the ones that don't match. Takes a few seconds per song |
| `py tools\to_aiff.py` | Converts FLAC/WAV to AIFF with identical audio. Originals go to `.originals_before_aiff\` |
| `py tools\fill_tags.py` | Shows which files lack details or cover art; add `--apply` to fill them from the CSV |

- **Why check:** a file can have the right name, length and tags and still be another song.
- **Why AIFF:** rekordbox drops the label, cover and some artists of WAV files, and older CDJs can't play FLAC.

### Another computer

To **play** the music, copy the playlist folders; nothing here needs installing. Titles, covers and genres are inside the files. To **download** there too, follow the first-time setup and also copy `Exports\` and `config.json`, which are not on GitHub.

---

## Settings

In `config.json` (local):

| Key | Default | Meaning |
|---|---|---|
| `slskd_url` | `http://localhost:5030` | slskd address |
| `slskd_user` / `slskd_pass` | `slskd` / — | slskd web login (`SLSKD_PASS` env var overrides) |
| `output_base` | this folder | where playlist folders and reports are created |
| `exports_dir` | `<output_base>\Exports` | where CSVs are read from |
| `staging_dir` | `<output_base>\.staging` | must match slskd's downloads folder |
| `slskd_exe` | — | path to `slskd.exe`, lets the script restart slskd if it crashes or hangs |
| `slskd_config` | — | path to the `slskd.yml` slskd was started with |
| `ffmpeg_dir` | — | folder with `ffmpeg.exe`, for `fetch_fallback.py` (only if not on PATH) |

At the top of the script:

| Setting | Default | Meaning |
|---|---|---|
| `SEARCH_WAIT` | `15` | seconds each search collects results |
| `QUEUE_TIMEOUT` | `90` | give up on a source that hasn't started sending |
| `STALL_TIMEOUT` | `90` | give up on a download that stopped progressing |
| `SLOW_ABORT_AFTER` | `720` | skip a source projected to take longer than this (only if another source is left) |
| `DOWNLOAD_TIMEOUT` | `900` | hard cap per download attempt |
| `MIN_BITRATE` | `128` | lossy files below this are ignored |
| `GOOD_BITRATE` | `256` | lossy files below this are only used when nothing better exists |
| `RETRY_MISSES_AFTER` | `21600` | seconds before a missed track is searched again (6 h) |

**Using it for another genre folder (e.g. `DJ\House`):** set `output_base` (and `staging_dir` if slskd's downloads folder stays elsewhere) in `config.json`, or copy the script and config to the new folder.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `No slskd password set` | Create `config.json` from `config.example.json` |
| `Connection refused` / login error at start | slskd isn't running, or the user/password in `config.json` doesn't match slskd |
| `Python was not found` | Use `py` instead of `python` |
| Lots of `NOT FOUND` | Normal for very new or obscure releases. Retry another day (different users are online), run `fetch_fallback.py`, or search by hand in slskd |
| `RECENT-MISS` for a track you want retried now | Delete `.recent_misses.json` and re-run |
| `slskd not ready … waiting` / `killed slskd` / `relaunched it` | slskd lost its Soulseek connection or crashed; the script recovers by itself. If it says "set slskd_exe", fill in `slskd_exe` in `config.json` or start slskd by hand |
| `DOWNLOAD FAILED` on every source | Uploaders are offline or have long queues. Re-run later; finished tracks are skipped |
| `enqueue error 500` | Soulseek server hiccup on peer lookup; the script retries twice automatically |
| Strange characters in the log | Set `$env:PYTHONIOENCODING="utf-8"` before running |
| Leftover files in `.staging` / `.incomplete` | Leftovers from failed or late downloads. Safe to delete when the script isn't running (matching ones in `.staging` are reused on the next run) |
| Wrong song saved | Delete the file from the playlist folder and re-run. If it keeps happening for one track, download it by hand in slskd |

> Keep the window (or Claude Code session) open while it runs. Closing it stops the downloads. Just re-run to continue where it stopped.
