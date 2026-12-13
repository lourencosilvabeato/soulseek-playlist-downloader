# Soulseek Playlist Downloader

Give it a Spotify playlist and it downloads every song from Soulseek in the best quality it can find, into one folder per playlist, ready for rekordbox or any other DJ software.

- **Picks the right file**: checks artist, title and length, and prefers lossless, then 256 kbps or better
- **Runs unattended**: tries up to 4 sources per song and recovers when the connection drops
- **Safe to run again**: songs you already have are skipped
- **Extra tools**: check that each song is really the right one, convert to AIFF, fill in missing details and covers

Made for and tested on Windows. Only download music you have the right to download.

## How it fits together

```
Spotify playlist  →  CSV file  →  this script  →  slskd  →  Soulseek
```

[Soulseek](https://www.slsknet.org) is a file-sharing network. [slskd](https://github.com/slskd/slskd) is a free program that connects to it and runs in the background. This script tells slskd what to search for and download.

## Setup (once)

### 1. Install Python and Git

In PowerShell, then close and reopen it (ffmpeg is for the extra tools):

```powershell
winget install --id Python.Python.3.12 -e
winget install --id Git.Git -e
winget install --id Gyan.FFmpeg -e
```

### 2. Download this project

```powershell
git clone https://github.com/lourencosilvabeato/soulseek-playlist-downloader.git
cd soulseek-playlist-downloader
py -m pip install -r requirements.txt
```

### 3. Set up slskd

1. Download the Windows version from the [slskd releases page](https://github.com/slskd/slskd/releases) and unzip it.
2. Run `slskd.exe` once. It creates a settings file, `slskd.yml`, in `%LOCALAPPDATA%\slskd`.
3. Open that file in Notepad and set the following. Change the folder paths to where you put this project, and choose your own names and passwords. Soulseek has no sign-up page: a new username is registered the first time you connect.

   ```yaml
   directories:
     incomplete: C:\path\to\soulseek-playlist-downloader\.incomplete
     downloads: C:\path\to\soulseek-playlist-downloader\.staging
   web:
     authentication:
       username: slskd
       password: choose-a-web-password
   soulseek:
     username: your-soulseek-name
     password: your-soulseek-password
   ```

4. Create those two folders, start slskd again, open <http://localhost:5030> and check that it says it is connected and logged in.

Soulseek works because people share: add a folder of your own under `shares` in `slskd.yml`. Some users block people who share nothing.

### 4. Tell the script your slskd password

Copy `config.example.json` to `config.json` and set `slskd_pass` to the **web** password from step 3. The rest can stay empty.

## Download a playlist

1. **Export it from Spotify.** Go to [Exportify](https://exportify.net), sign in with Spotify and export the playlist as CSV.
2. **Put the CSV in a folder called `Exports`** inside this project. The file name becomes the folder name: `Exports\my playlist.csv` → `my playlist\`.
3. **Start slskd** and wait until it is connected.
4. **Run:**

   ```powershell
   py download_playlists.py "my playlist"
   ```

   Part of the name is enough. Without a name, it does every playlist in `Exports`.

5. **Look at `my playlist\_report.txt`** to see what was found and what is missing.

### Several genres (optional)

To keep music in one folder per genre, outside this project, set `library` in `config.json` to the folder that holds them. Each genre folder has its own `Exports`:

```
Music\
  House\Exports\Deep House.csv   →  House\Deep House\
  Techno\Exports\Warehouse.csv   →  Techno\Warehouse\
```

Then `py download_playlists.py "House"` does every playlist in the House folder. `fetch_fallback.py` and the tools below accept a genre name too.

A big playlist can take hours. You can stop with `Ctrl+C` and run it again later. Added songs on Spotify? Export again, replace the CSV and run it again.

## After downloading

Optional, in this order. Add part of a playlist name to do only that one.

| Command | What it does |
|---|---|
| `py tools\status.py` | Counts present, missing and low-quality songs |
| `py tools\check_songs.py` | Compares each song's sound with Spotify's preview and lists the ones that don't match. A song can have the right name and length and still be wrong |
| `py tools\to_aiff.py` | Converts FLAC and WAV to AIFF with identical sound. Useful for rekordbox, which loses some details of WAV files, and older CDJs, which can't play FLAC. Originals are kept in `.originals_before_aiff\`, next to the playlist folders |
| `py tools\fill_tags.py` | Lists songs with missing details or cover; add `--apply` to fill them in |

**Next step for rekordbox users:** [djcues-techno](https://github.com/lourencosilvabeato/djcues-techno) sets hot cues and memory cues automatically.

## Songs Soulseek does not have

For tracks Soulseek doesn't have at all:

```powershell
py fetch_fallback.py            # all playlists
py fetch_fallback.py "my playlist"  # only matching playlists
```

For every track still missing it searches **SoundCloud**, then **YouTube** (via `yt-dlp`), using the same artist/title matching and a 70%–150% length check. On SoundCloud it takes the original upload if the artist enabled direct downloads; otherwise, like on YouTube, it gets the streaming version, which is **lossy, about 128–160 kbps AAC (`.m4a`)**. Every file it saves is listed in `_fallback_log.json`; replace these when a better copy turns up (delete the file and run `download_playlists.py` again). "Free download" links behind a follow/e-mail gate (Hypeddit etc.) can't be automated: grab those by hand for full quality.

Needs the packages in `requirements.txt` and ffmpeg (`winget install Gyan.FFmpeg`; set `ffmpeg_dir` in `config.json` if it isn't on PATH).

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

**If slskd itself has problems**: before every track the script checks that slskd is up and logged in to Soulseek. If the Soulseek connection is lost it waits; after 90 s it asks slskd to reconnect, after 4 minutes it kills and restarts slskd; if slskd crashed, it restarts it after 30 s. Restarting needs `slskd_exe` (and `slskd_config`) in `config.json`; slskd is started as an independent process, so stopping the script never stops slskd.

Files are saved as `<First Artist> - <Track Name>.<ext>`.

## Settings

In `config.json` (local):

| Key | Default | Meaning |
|---|---|---|
| `slskd_url` | `http://localhost:5030` | slskd address |
| `slskd_user` / `slskd_pass` | `slskd` / — | slskd web login (`SLSKD_PASS` env var overrides) |
| `library` | — | folder with one subfolder per genre, each with its own `Exports` (see [Several genres](#several-genres-optional)). Replaces `output_base` and `exports_dir` for playlists |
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

## Your files stay on your computer

Git ignores everything except the program itself. Your music, playlists, reports and `config.json` (which holds your password) are never uploaded.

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

> Keep the window open while it runs. Closing it stops the downloads. Just re-run to continue where it stopped.
