# Soulseek Playlist Downloader

Downloads every track from exported Spotify playlists through Soulseek (via **slskd**), picks the best available quality, and organises the files into one folder per playlist.

Script: `download_playlists.py`

---

## Folder layout

The repo folder is also the working folder. Only the files marked *(git)* are tracked; everything else is ignored by `.gitignore`.

```
Techno\
├── download_playlists.py     <- the script (git)
├── config.example.json       <- settings template (git)
├── config.json               <- your settings, incl. slskd password (local only)
├── README.md / CLAUDE.md     <- docs (git)
├── Exports\                  <- put playlist CSVs here (one CSV = one playlist)
├── <playlist name>\          <- downloaded tracks + _report.txt (created automatically)
├── _master_report.txt        <- summary of the last run
├── download_log.txt          <- full log (when run with logging, see below)
├── .staging\                 <- slskd's finished-downloads folder (temporary)
└── .incomplete\              <- slskd's in-progress folder (temporary)
```

---

## First-time setup

1. **Python 3** with `requests`: `py -m pip install requests`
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

For each track it searches Soulseek for `"<first artist> <title>"`. If that finds nothing it retries broader searches: normalised artist + title, the title alone, then each artist alone (with more results). Then:

1. **Only accepts files that really are the track.** The file name must contain every word of the title ("Original Mix", "Extended Mix", "Radio Edit", "feat. …" etc. are ignored), and the file path must contain one of the artists' names. Accents and characters like `Ø` are normalised. Locked files and clips shorter than half the track are skipped.
2. **Ranks the matches by:**
   1. Length within ±8 s of the Spotify version (filters out other versions)
   2. No extra "remix / edit / bootleg / VIP / live…" in the name unless the Spotify title has it
   3. The uploader has a free upload slot (starts sooner)
   4. Lossless (FLAC/WAV/AIFF…) over lossy
   5. Shorter uploader queue
   6. Bitrate / size (MP3 320 > 256 > 192; anything under 128 kbps is ignored)
   7. Upload speed
3. **Tries up to 4 different uploaders.** A source is dropped if it hasn't started sending after 90 s, stops progressing for 90 s, or runs past 15 minutes; the transfer is then cancelled in slskd.

Files are saved as `<First Artist> - <Track Name>.<ext>`.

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

At the top of the script:

| Setting | Default | Meaning |
|---|---|---|
| `SEARCH_WAIT` | `15` | seconds each search collects results |
| `QUEUE_TIMEOUT` | `90` | give up on a source that hasn't started sending |
| `STALL_TIMEOUT` | `90` | give up on a download that stopped progressing |
| `DOWNLOAD_TIMEOUT` | `900` | hard cap per download attempt |
| `MIN_BITRATE` | `128` | lossy files below this are ignored |

**Using it for another genre folder (e.g. `DJ\House`):** set `output_base` (and `staging_dir` if slskd's downloads folder stays elsewhere) in `config.json`, or copy the script and config to the new folder.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `No slskd password set` | Create `config.json` from `config.example.json` |
| `Connection refused` / login error at start | slskd isn't running, or the user/password in `config.json` doesn't match slskd |
| `Python was not found` | Use `py` instead of `python` |
| Lots of `NOT FOUND` | Normal for very new or obscure releases. Retry another day (different users are online), or search by hand in slskd |
| `DOWNLOAD FAILED` on every source | Uploaders are offline or have long queues. Re-run later; finished tracks are skipped |
| `enqueue error 500` | Soulseek server hiccup on peer lookup; the script retries twice automatically |
| Strange characters in the log | Set `$env:PYTHONIOENCODING="utf-8"` before running |
| Leftover files in `.staging` / `.incomplete` | Leftovers from failed or late downloads. Safe to delete when the script isn't running (matching ones in `.staging` are reused on the next run) |
| Wrong song saved | Delete the file from the playlist folder and re-run. If it keeps happening for one track, download it by hand in slskd |

> Keep the window (or Claude Code session) open while it runs. Closing it stops the downloads. Just re-run to continue where it stopped.
