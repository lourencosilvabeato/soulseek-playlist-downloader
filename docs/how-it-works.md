# How it works, and all settings

For setup and use, see the [README](../README.md).

**On this page:** [How it picks a file](#how-it-picks-a-file) · [Settings](#settings) · [Project structure](#project-structure)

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

In `config.json`:

| Key | Default | Meaning |
|---|---|---|
| `slskd_url` | `http://localhost:5030` | slskd address |
| `slskd_user` / `slskd_pass` | `slskd` / — | slskd web login (`SLSKD_PASS` env var overrides) |
| `library` | — | folder with one subfolder per genre, each with its own `Exports` (see [Several genres](../README.md#several-genres-optional)). Replaces `output_base` and `exports_dir` for playlists |
| `output_base` | this folder | where playlist folders and reports are created |
| `exports_dir` | `<output_base>\Exports` | where CSVs are read from |
| `staging_dir` | `<output_base>\.staging` | must match slskd's downloads folder |
| `slskd_exe` | — | path to `slskd.exe`, lets the script restart slskd if it crashes or hangs |
| `slskd_config` | — | path to the `slskd.yml` slskd was started with |
| `ffmpeg_dir` | — | folder with `ffmpeg.exe`, for `fetch_fallback.py` (only if not on PATH) |

At the top of `download_playlists.py`:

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

## Project structure

```
download_playlists.py   # The main script: search, pick, download, report
fetch_fallback.py       # SoundCloud and YouTube, for songs Soulseek lacks
config.example.json     # Copy to config.json and fill in
requirements.txt        # Python packages
tools/
    status.py           # Counts present, missing and low-quality songs
    check_songs.py      # Compares each song with Spotify's preview
    to_aiff.py          # FLAC/WAV to AIFF
    fill_tags.py        # Fills in missing details and covers
    _common.py          # Shared by the tools
```

`.gitignore` lists the files Git may see and ignores everything else, so music and passwords can't be uploaded by accident. When you add a file to the project, add it there too.
