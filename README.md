# Soulseek Playlist Downloader

Give it a Spotify playlist and it downloads every song from Soulseek in the best quality it can find, into one folder per playlist, ready for rekordbox or any other DJ software.

- **Picks the right file**: checks artist, title and length, and prefers lossless, then 256 kbps or better
- **Runs unattended**: tries up to 4 sources per song and recovers when the connection drops
- **Safe to run again**: songs you already have are skipped
- **Extra tools**: check that each song is really the right one, convert to AIFF, fill in missing details and covers

Made for and tested on Windows. Only download music you have the right to download.

## What you need

- **Windows** with **Python**, **Git** and **ffmpeg** (installed in step 1)
- **slskd**, a free program that connects to Soulseek (step 3)
- **A Spotify account**, to export your playlists
- **Access to this repo.** It is private: ask the owner to invite your GitHub account, then accept the invitation

## How it fits together

```
Spotify playlist  →  CSV file  →  this script  →  slskd  →  Soulseek
```

[Soulseek](https://www.slsknet.org) is a file-sharing network. [slskd](https://github.com/slskd/slskd) is a free program that connects to it and runs in the background. This script tells slskd what to search for and download.

## Setup (once)

### 1. Install Python, Git and ffmpeg

In PowerShell, then close and reopen it:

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

Git may open a window to sign in to GitHub: use the account that was invited. To update later: `git pull`, then the last line again.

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

4. Create those folders, plus one for your playlists, from the project folder in PowerShell:

   ```powershell
   mkdir .incomplete, .staging, Exports
   ```

5. Start slskd again, open <http://localhost:5030> and check that it says it is connected and logged in.

Soulseek works because people share: add a folder of your own under `shares` in `slskd.yml`. Some users block people who share nothing.

### 4. Tell the script your slskd password

```powershell
copy config.example.json config.json
notepad config.json
```

Set `slskd_pass` to the **web** password from step 3 (not the Soulseek one). The rest can stay as it is. [All settings](docs/how-it-works.md#settings)

## Download a playlist

1. **Export it from Spotify.** Go to [Exportify](https://exportify.net), sign in with Spotify and export the playlist as CSV.
2. **Put the CSV in the `Exports` folder** inside this project. The file name becomes the folder name: `Exports\my playlist.csv` → `my playlist\`.
3. **Start slskd** and wait until it is connected.
4. **Run:**

   ```powershell
   py download_playlists.py "my playlist"
   ```

   Part of the name is enough. Without a name, it does every playlist in `Exports`.

5. **Look at `my playlist\_report.txt`** to see what was found and what is missing.

A big playlist can take hours. Keep the window open while it runs. You can stop with `Ctrl+C` and run it again later; it continues where it stopped. Added songs on Spotify? Export again, replace the CSV and run it again.

### Several genres (optional)

To keep music in one folder per genre, outside this project, set `library` in `config.json` to the folder that holds them. Each genre folder has its own `Exports`:

```
Music\
  House\Exports\Deep House.csv   →  House\Deep House\
  Techno\Exports\Warehouse.csv   →  Techno\Warehouse\
```

Then `py download_playlists.py "House"` does every playlist in the House folder. `fetch_fallback.py` and the tools below accept a genre name too.

## After downloading

Optional, in this order. Add part of a playlist name to do only that one.

| Command | What it does |
|---|---|
| `py tools\status.py` | Counts present, missing and low-quality songs |
| `py tools\check_songs.py` | Compares each song's sound with Spotify's preview and lists the ones that don't match. A song can have the right name and length and still be wrong |
| `py tools\to_aiff.py` | Converts FLAC and WAV to AIFF with identical sound. Useful for rekordbox, which loses some details of WAV files, and older CDJs, which can't play FLAC. Originals are kept in `.originals_before_aiff\`, next to the playlist folders |
| `py tools\fill_tags.py` | Lists songs with missing details or cover; add `--apply` to fill them in |

**Next step for rekordbox users:** [rekordbox-auto-cues](https://github.com/lourencosilvabeato/rekordbox-auto-cues) sets hot cues and memory cues automatically.

## Songs Soulseek does not have

```powershell
py fetch_fallback.py "my playlist"
```

This looks for every song that is still missing on **SoundCloud**, then **YouTube**. Expect lower quality, usually 128 to 160 kbps. It also accepts sped-up or slowed uploads now and then, so run `py tools\check_songs.py` afterwards.

The songs it saved are listed in `_fallback_log.json`. To replace one with a better copy later, delete the file and run `download_playlists.py` again.

## Your files stay on your computer

Git ignores everything except the program itself. Your music, playlists, reports and `config.json` (which holds your password) are never uploaded.

## Troubleshooting

| Problem | Fix |
|---|---|
| `No slskd password set` | Create `config.json` from `config.example.json` |
| `slskd not ready (down)` right at the start | slskd isn't running. Start it; the script continues by itself |
| `401` / login error at start | The user or password in `config.json` doesn't match the **web** login in `slskd.yml` |
| `Python was not found` | Use `py` instead of `python` |
| Lots of `NOT FOUND` | Normal for very new or obscure releases. Retry another day (different users are online), run `fetch_fallback.py`, or search by hand in slskd |
| `RECENT-MISS` for a track you want retried now | Delete `.recent_misses.json` and re-run |
| `slskd not ready … waiting` / `killed slskd` / `relaunched it` | slskd lost its Soulseek connection or crashed; the script recovers by itself. If it says "set slskd_exe", fill in `slskd_exe` in `config.json` or start slskd by hand |
| `DOWNLOAD FAILED` on every source | Uploaders are offline or have long queues. Re-run later; finished tracks are skipped |
| `enqueue error 500` | Soulseek server hiccup on peer lookup; the script retries twice automatically |
| Strange characters in the log | Set `$env:PYTHONIOENCODING="utf-8"` before running |
| Leftover files in `.staging` / `.incomplete` | Leftovers from failed or late downloads. Safe to delete when the script isn't running (matching ones in `.staging` are reused on the next run) |
| Wrong song saved | Delete the file from the playlist folder and re-run. If it keeps happening for one track, download it by hand in slskd |

## More

- [How it works, and all settings](docs/how-it-works.md): how it picks a file, what every setting does, project structure
- [rekordbox-auto-cues](https://github.com/lourencosilvabeato/rekordbox-auto-cues): the next step, sets cue points in rekordbox
