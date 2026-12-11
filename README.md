# Claude-s-youtube-to-mp4
this code was made by claude,use your own risk. because it hasbest thing than website but you need to install yt-dlp, ffmpeg and some in script (i updated moreand more)

Now claude ai will speak up on the mic

# YouTube Downloader (GUI)

A simple desktop app, built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and FFmpeg, that downloads:

- **Video as MP4**, from 144p up to 8K (4320p), with no re-encoding by default
- **Audio** as MP3 or WAV
- **Thumbnails** as high-quality JPG, cropped to a true 16:9 (no black bars)
- Any **combination** of the above in one click (e.g. Video + Thumbnail, Video + MP3, Everything)

It has a window (Tkinter), a text menu, and a command-line mode.

> **Use responsibly.** Only download videos you own, that are Creative Commons or public domain,
> or that you have permission to download. Downloading other people's videos may violate
> YouTube's Terms of Service and copyright law. You are responsible for how you use this tool.

## Features

- Quality list: 144p, 240p, 360p, 480p, 720p, 1080p, 1440p (2K), 2160p (4K), 4320p (8K), or best available
- **Check** button shows the video title and which qualities that video really has
- Codec choices for MP4: best available, VP9, AV1, H.264 (up to 1080p), or convert to H.264 / H.265
- Original-quality downloads are never re-encoded: same duration, resolution and frame rate
- After each MP4 the app prints what is inside the file (codec, resolution, fps, duration, size)
- Live file list while files are being written, progress bar, speed and ETA
- Separate save folders for video, audio and thumbnails
- Resumes interrupted downloads
- Playlist support
- FFmpeg is found automatically (no folder needed in most cases)

## Requirements

| What | Why |
| --- | --- |
| Python 3.10 or newer | runs the app |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) with its extras | downloads from YouTube |
| [FFmpeg](https://ffmpeg.org) | joins video + audio, makes MP3/WAV, crops thumbnails |
| [Deno](https://deno.com) | YouTube now needs a JavaScript runtime for yt-dlp |

## Install

```bash
git clone https://github.com/YOUR-USERNAME/yt-downloader-gui.git
cd yt-downloader-gui
python -m pip install -U "yt-dlp[default]"
```

Install FFmpeg and Deno:

```bash
# Windows
winget install Gyan.FFmpeg
winget install DenoLand.Deno

# macOS
brew install ffmpeg deno

# Debian / Ubuntu
sudo apt install ffmpeg python3-tk
# Deno: see https://docs.deno.com/runtime/getting_started/installation/
```

Close and reopen your terminal afterwards so the new programs are found.

No FFmpeg install? As a backup you can run `python -m pip install static-ffmpeg`.
The app will then fetch its own FFmpeg the first time you download.

## Usage

### Window (default)

```bash
python yt_downloader.py
```

1. Paste the link and press **Check** (optional, shows available qualities).
2. Tick what you want: Video, MP3, WAV, Thumbnail (or use a Quick pick).
3. Choose the video quality and the MP4 codec.
4. Choose where to save, then press **Download**.

### Text menu

```bash
python yt_downloader.py --text
```

### Command line

```bash
python yt_downloader.py video "URL"                  # best quality, up to 8K
python yt_downloader.py video "URL" -q 1080          # cap at 1080p
python yt_downloader.py video "URL" -c vp9           # prefer VP9
python yt_downloader.py video+thumb "URL"            # video + thumbnail
python yt_downloader.py video+audio "URL" -f mp3     # video + MP3
python yt_downloader.py audio "URL" -f wav           # WAV
python yt_downloader.py thumb "URL"                  # 16:9 JPG thumbnail
python yt_downloader.py all "URL"                    # video + MP3 + thumbnail
python yt_downloader.py formats "URL"                # list available heights
```

Options: `-o FOLDER` output folder, `-q HEIGHT` max quality, `-f mp3|wav` audio format,
`-c original|vp9|av1|h264|convert|convert265` codec, `--playlist` whole playlist.

## MP4 codec options

| Option | Re-encodes? | Notes |
| --- | --- | --- |
| Best available | No | Highest quality YouTube has. Works for 1440p, 4K and 8K |
| VP9 | No | 1440p / 4K / 8K. Plays in VLC and most modern players |
| AV1 | No | Smaller files. Needs AV1 support or VLC |
| H.264 from YouTube | No | Plays everywhere, but YouTube only offers it up to 1080p |
| Convert to H.264 | Yes | Near-lossless, slow, large file, plays everywhere |
| Convert to H.265 (HEVC) | Yes | Near-lossless, slow, smaller than H.264 |

**Sound but no picture?** 4K/8K videos use VP9 or AV1, which the default Windows player
may not show. Open the file in [VLC](https://www.videolan.org), or use a Convert option.

## Troubleshooting

- **Downloads suddenly fail:** YouTube changes often. Update with
  `python -m pip install -U "yt-dlp[default]"` (note the capital `-U`).
- **"No supported JavaScript runtime":** install Deno (see above) and reopen your terminal.
- **"ffmpeg is not installed" / FFmpeg not found:** install FFmpeg (see above), or
  `python -m pip install static-ffmpeg`, or use **Browse** next to *FFmpeg (optional)*.
- **The window does not open on Linux:** `sudo apt install python3-tk`.
- **Files over 4 GB fail to save:** the drive is probably FAT32. Use NTFS or exFAT.

## License

MIT, see [LICENSE](LICENSE). This project is not affiliated with YouTube or Google.
