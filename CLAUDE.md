# CLAUDE.md — Soulseek Playlist Downloader

Context for an agent picking this project up. Human how-to is in `README.md`; read it too.

## What this is

One Python script (`download_playlists.py`) that takes Spotify playlist CSV exports (Exportify format), searches Soulseek for each track through a local **slskd** instance's REST API (`/api/v0/...`), downloads the best matching file and saves it as `<First Artist> - <Track Name>.<ext>` in one folder per playlist, then writes `_report.txt` per playlist and `_master_report.txt`.

It is the first step of the owner's DJ pipeline: **download (this repo) → import + analyze in rekordbox → place cues with djcues-techno → move to the DJ computer by USB**. The cue tool is a separate repo: https://github.com/lourencosilvabeato/djcues-techno (local clone `C:\Users\loure\Music\DJ\djcues`). The two only share files on disk, no code.

- Repo: https://github.com/lourencosilvabeato/soulseek-playlist-downloader (private, branch `main`)
- Local folder: `C:\Users\loure\Music\DJ\Techno` — the repo **is** the working folder.
- Owner: techno DJ, Pioneer DDJ-FLX4, rekordbox free plan, two Windows PCs. This PC (prep/download) runs this script; the other PC is the one used to play.

## Layout and what's tracked

`.gitignore` is a **whitelist** (`*` then `!file`). Tracked: `download_playlists.py`, `config.example.json`, `README.md`, `CLAUDE.md`, `.gitignore`. Everything else is local data and must never be committed: downloaded audio and playlist folders, `Exports\*.csv` (personal playlists), `config.json` (slskd password), logs, `.staging\`, `.incomplete\`, `download_playlists.py.bak` (pre-matching-fixes original, local only). When adding a new tracked file, add a `!name` line.

## Running

- Windows, PowerShell. Use **`py`**, never `python` (the Microsoft Store stub).
- `py download_playlists.py` (all CSVs) or `py download_playlists.py "part-of-name"`.
- Long runs with a log: `$env:PYTHONIOENCODING="utf-8"; py download_playlists.py *> download_log.txt`
- Needs slskd running at `http://localhost:5030`, with slskd's downloads dir = `.staging` and incomplete dir = `.incomplete` in this folder.
- Runs take hours (~15 s per search plus downloads). Run long jobs in the background and don't kill a run you didn't start. Re-running is safe: present files are skipped and matches in `.staging` are reused.
- No test suite. To check a change without slskd, import the module and call the pure functions (`norm`, `title_tokens`, `matches_track`, `pick_candidates`, `score_file`, `quality_label`) with made-up data.

## Config

`config.json` (gitignored, template `config.example.json`): `slskd_url`, `slskd_user`, `slskd_pass`, optional `output_base` / `exports_dir` / `staging_dir` (default: script folder, `Exports`, `.staging`). `SLSKD_PASS` env var overrides the password. Never put credentials, the Soulseek username or `C:\Users\...` paths back into the script. Tuning constants (`SEARCH_WAIT`, `QUEUE_TIMEOUT`, `STALL_TIMEOUT`, `DOWNLOAD_TIMEOUT`, `MIN_BITRATE`) stay at the top of the script.

## How the code works (map)

- `authenticate()` gets a bearer token from slskd.
- `search_tracks(query, response_limit)` creates a search, polls up to `SEARCH_WAIT`, returns responses, deletes the search.
- Matching: `norm()` (accents, `Ø→o`, `&→and`, punctuation stripped), `title_tokens()` (drops feat./Original Mix/Extended Mix/Radio Edit/remaster etc.), `matches_track()` (every title word in the **file name** + all words of at least one artist anywhere in the **path**).
- `pick_candidates()` filters (locked, < 0.5× duration, < 128 kbps, non-match) and ranks by tuple `(duration within ±8 s, no unexpected version word, free slot, lossless, short queue, bitrate/size score, speed)`; returns up to 4, one per uploader.
- `process_playlist()`: skip if present → reuse from `.staging` → search with fallback queries (artist+title, normalised artist+title, title only, each artist alone with limit 100) → try candidates in order.
- `start_download()` retries enqueue on HTTP 500 (Soulseek peer-lookup hiccup). `wait_for_download()` polls the transfer and gives up after `QUEUE_TIMEOUT` with no bytes, `STALL_TIMEOUT` with no progress, or `DOWNLOAD_TIMEOUT` total, then `cancel_download()` removes the transfer. `_scan_for_file()` finds the finished file in `.staging` (handles slskd's `_<digits>` duplicate suffix).
- `verify_playlist()` + `write_report()` compare the CSV with disk.

## Status (2026-12-09)

- Four playlists in `Exports\`: `ai_ai_até_pica` (185 tracks), `compro_uma_por_20€` (85), `schranzzzzzzz` (110), `só_mando_meia` (93).
- Only `ai_ai_até_pica` has been run so far: ~46 files on disk. First run (`download_log_run1.txt`): 39 saved, 30 not found, 10 failed on every source. Matching and timeout logic were reworked after that run (the `.bak` is the version before). A second run had started (`download_log.txt`).
- Not yet run: the other three playlists.

## Open ideas / known gaps

- Many NOT FOUND are new or obscure releases; some are matching misses (e.g. artist names with special characters like `KHØNG`, titles with versions like `Intoxicated 2.0`). Check the log before loosening `matches_track()`, since a looser match risks saving the wrong song.
- The skip check only matches the exact file name `<First Artist> - <Track Name>`. Renaming files by hand makes the script download them again.
- Quality counts for skipped/staged files use bitrate 0, so MP3s show as plain "MP3" in reports.
- Files aren't tagged (ID3/Vorbis). rekordbox reads tags, so tagging from the CSV metadata would be a useful addition.

## Working rules

- The owner wants questions asked **before** acting on anything ambiguous.
- Keep `README.md` (human how-to) and this file in sync with the code when behavior or settings change.
- Commit only when asked; messages end with the attribution line given by the harness.
