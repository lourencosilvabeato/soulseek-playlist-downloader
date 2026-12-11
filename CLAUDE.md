# CLAUDE.md — Soulseek Playlist Downloader

Context for an agent picking this project up. Human how-to is in `README.md`; read it too.

## What this is

The main script (`download_playlists.py`) takes Spotify playlist CSV exports (Exportify format), searches Soulseek for each track through a local **slskd** instance's REST API (`/api/v0/...`), downloads the best matching file and saves it as `<First Artist> - <Track Name>.<ext>` in one folder per playlist, then writes `_report.txt` per playlist and `_master_report.txt`. `tools/` checks, converts and tags the result.

It is the first step of the owner's DJ pipeline: **download (this repo) → import + analyze in rekordbox → place cues with djcues-techno → move to the DJ computer by USB**. The cue tool is a separate repo: https://github.com/lourencosilvabeato/djcues-techno (local clone `C:\Users\loure\Music\DJ\djcues`). The two only share files on disk, no code.

- Repo: https://github.com/lourencosilvabeato/soulseek-playlist-downloader (private, branch `main`)
- Local folder: `C:\Users\loure\Music\DJ\Techno` — the repo **is** the working folder.
- Owner: techno DJ, Pioneer DDJ-FLX4, rekordbox free plan, two Windows PCs. This PC (prep/download) runs this script; the other PC is the one used to play.

## Layout and what's tracked

`.gitignore` is a **whitelist** (`*` then `!file`). Tracked: `download_playlists.py`, `fetch_fallback.py`, `config.example.json`, `tools/*.py`, `requirements.txt`, `README.md`, `CLAUDE.md`, `.gitignore`. Everything else is local data and must never be committed: downloaded audio and playlist folders, `Exports\*.csv` (personal playlists), `config.json` (slskd password), logs, `.staging\`, `.incomplete\`, `download_playlists.py.bak` (pre-matching-fixes original, local only), `.recent_misses*.json`, `_fallback_log.json`. When adding a new tracked file, add a `!name` line.

## Running

- Windows, PowerShell. Use **`py`**, never `python` (the Microsoft Store stub).
- `py download_playlists.py` (all CSVs) or `py download_playlists.py "part-of-name"`.
- Long runs with a log: `$env:PYTHONIOENCODING="utf-8"; py download_playlists.py *> download_log.txt`
- Needs slskd running at `http://localhost:5030`, with slskd's downloads dir = `.staging` and incomplete dir = `.incomplete` in this folder.
- Runs take hours (~15 s per search plus downloads). Run long jobs in the background and don't kill a run you didn't start. Re-running is safe: present files are skipped and matches in `.staging` are reused.
- No test suite. To check a change without slskd, import the module and call the pure functions (`norm`, `title_tokens`, `matches_track`, `pick_candidates`, `score_file`, `quality_label`) with made-up data.

## Config

`config.json` (gitignored, template `config.example.json`): `slskd_url`, `slskd_user`, `slskd_pass`, optional `output_base` / `exports_dir` / `staging_dir` (default: script folder, `Exports`, `.staging`), optional `slskd_exe` / `slskd_config` (lets the script restart slskd) and `ffmpeg_dir` (for `fetch_fallback.py`). On this PC slskd lives in `C:\Users\loure\slskd\` (exe in `bin\`, real config `slskd.yml` there, not the one in AppData). `SLSKD_PASS` env var overrides the password. Never put credentials, the Soulseek username or `C:\Users\...` paths back into the script. Tuning constants (`SEARCH_WAIT`, `QUEUE_TIMEOUT`, `STALL_TIMEOUT`, `DOWNLOAD_TIMEOUT`, `MIN_BITRATE`, `GOOD_BITRATE`; `SLOW_ABORT_AFTER`, `RETRY_MISSES_AFTER` further down) stay in the script.

## How the code works (map)

- `authenticate()` gets a bearer token from slskd. `ensure_slskd()` runs before every track (and at startup): waits while slskd is offline, `PUT /api/v0/server` to reconnect after 90 s, kills + relaunches after 240 s, relaunches after 30 s if down. `_launch_slskd()` starts it via `cmd /c start` so it is **not** a child of the script (killing the script must not kill slskd).
- `search_tracks(query, response_limit)` creates a search, polls up to `SEARCH_WAIT`, then **stops it (`PUT /searches/{id}`) and waits for `Completed` before reading `/responses`** — slskd returns an empty list while a search is still running (this bug cost ~25% of tracks before it was found) — then deletes it. Deleting an unfinished search caused DB concurrency errors that destabilised slskd.
- Matching: `norm()` (accents, `Ø→o`, `&→and`, punctuation stripped), `title_tokens()` (drops feat./Original/Extended/Radio/Short/Club Mix/remaster), `matches_track()` (every title word in the **file name** + all words of one artist anywhere in the **path**; spaced-letter names compared joined; short titles with the artist only in the folder may not have extra words in the file name).
- `pick_candidates()` filters (locked, < 0.7× or > 2.5× duration, oversized for the duration, < `MIN_BITRATE`, non-match, version word + > 20 s off) and ranks by `(duration ±8 s, no unexpected version word, ≥ GOOD_BITRATE, free slot, lossless, short queue, bitrate/size, speed)`; up to 4, one per uploader.
- `process_playlist()`: skip if present → copy from another playlist folder → reuse from `.staging` → skip if missed < 6 h ago in any playlist (`.recent_misses.json`) → searches (artist+title, normalised artist+title, title only, normalised artist+main title, each artist alone with limit 100, joined spaced name) → try candidates in order.
- `start_download()` retries enqueue on HTTP 500. `wait_for_download()` gives up after `QUEUE_TIMEOUT` with no bytes, `STALL_TIMEOUT` with no progress, `SLOW_ABORT_AFTER` projected time when another candidate is left, or `DOWNLOAD_TIMEOUT`, then `cancel_download()` removes the transfer. `_scan_for_file()` finds the finished file in `.staging` (handles slskd's `_<digits>` duplicate suffix).
- `verify_playlist()` + `write_report()` compare the CSV with disk.
- `fetch_fallback.py`: for tracks still missing, SoundCloud then YouTube via the `yt_dlp` Python API, same `matches_track()` + 0.7–1.5× duration; SoundCloud original if downloadable, else best stream (AAC ~160). Logs to `_fallback_log.json`. Lower quality by design: those files should be replaced later.

## tools/

Post-download scripts sharing `tools/_common.py` (imports `download_playlists`): `status.py`, `check_songs.py` (cross-correlates Spotify's 30 s preview with the file; < 0.2 = wrong song or different speed, 0.2-0.6 = unclear; needs numpy), `to_aiff.py` (verifies audio md5 before moving the original to `.originals_before_aiff/`), `fill_tags.py` (fills only empty fields, dry run by default).

## Status (2026-12-11)

- 5 playlists, 373/374 unique songs (583/584 entries): `ai_ai_até_pica` 184/185, `bounce` 111, `compro_uma_por_20€` 85, `schranzzzzzzz` 110, `só_mando_meia` 93. Missing: NIKOLINA - Guataqui. 35 songs are ~160 kbps AAC.
- All lossless files are AIFF. All songs compared with Spotify's preview; the wrong ones (Smile, In The Crowd, Move It, Evil Within) were replaced. Tags and genres are in the files.
- **Genres** (owner's choices): `schranzzzzzzz` = all Schranz (also in other playlists); `bounce` = only Bounce or Hard Bounce (155+ BPM); others one of Hard Techno, Acid, Industrial, Hardstyle, Hypertechno, Big Room, Trance, Techno, Hardcore, Baile Funk, Gabber, Psytrance, Hard Groove. No "Hard House". One genre per song; secondary styles such as Emotional Schranz become rekordbox My Tags.
- Backups: `.originals_before_aiff\` (12 GB), `.replaced\` (2.4 GB): don't delete without asking. Working files in `.session\`.
- Owner prefers extended versions (256+ kbps). Current state for resuming: `..\HANDOFF.md`.

### Lessons
- slskd rejects concurrent searches (HTTP 429): run one at a time. `response_limit=25` on title searches hides many results; 250 found more.
- Right name, length and tags don't prove a file is the right song: run `check_songs.py`.
- `YÅ - Payback` falsely matches artist "Payback" / "Watch Ya Step".

## Open ideas / known gaps

- Remaining misses are mostly new/obscure releases or free downloads behind follow-gates (Hypeddit). Check the log before loosening `matches_track()`: looser matching saved wrong songs twice ("Sounds of Moog", a mashup) before the current rules.
- Owner's quality rule: prefer lossless / ≥ 256 kbps; 128 kbps only if nothing better exists, flagged for later replacement.
- The skip check only matches the exact file name `<First Artist> - <Track Name>`. Renaming files by hand makes the script download them again.
- Quality counts for skipped/staged files use bitrate 0, so MP3s show as plain "MP3" in reports.

## Working rules

- The owner wants questions asked **before** acting on anything ambiguous.
- Keep `README.md` (human how-to) and this file in sync with the code when behavior or settings change.
- Commit only when asked; messages end with the attribution line given by the harness.
