#!/usr/bin/env python3
"""
YouTube Downloader - Video (144p to 8K MP4), MP3/WAV audio, Thumbnails

SETUP (one time):
    pip install -U yt-dlp
    Install FFmpeg (winget install ffmpeg / brew install ffmpeg / sudo apt install ffmpeg)

WINDOW (GUI) MODE - default, just run it:
    python yt_downloader.py
    (Linux only, if the window does not open: sudo apt install python3-tk)

TERMINAL MENU MODE:
    python yt_downloader.py --text

COMMAND MODE (optional):
    python yt_downloader.py video "URL" -q 1080
    python yt_downloader.py audio "URL" -f wav
    python yt_downloader.py thumb "URL"
    python yt_downloader.py all   "URL"

Only download content you own, that is Creative Commons / public domain,
or that you have permission to download. Respect YouTube's Terms of Service.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

try:
    import yt_dlp
except ImportError:
    sys.exit("yt-dlp is not installed. Run:  pip install -U yt-dlp")

# Quality list: height -> label
QUALITIES = [
    (144, "144p"),
    (240, "240p"),
    (360, "360p"),
    (480, "480p (SD)"),
    (720, "720p (HD)"),
    (1080, "1080p (Full HD)"),
    (1440, "1440p (2K)"),
    (2160, "2160p (4K)"),
    (4320, "4320p (8K)"),
]


def _has_ffmpeg(folder: Path) -> bool:
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    return (folder / exe).exists()


def find_ffmpeg():
    """Return the folder that contains ffmpeg, or None.
    Checks PATH first, then the script's folder and common places (C: to H: drives)."""
    found = shutil.which("ffmpeg")
    if found:
        return str(Path(found).parent)

    here = Path(__file__).resolve().parent
    roots = [here, here / "ffmpeg", Path.home() / "ffmpeg", Path.home() / "Downloads"]
    if os.name == "nt":
        for d in "CDEFGH":
            roots += [Path(f"{d}:\\"), Path(f"{d}:\\ffmpeg")]

    for root in roots:
        try:
            if not root.exists():
                continue
            for cand in (root, root / "bin"):
                if _has_ffmpeg(cand):
                    return str(cand)
            for sub in root.glob("ffmpeg*"):      # e.g. ffmpeg-7.1-full_build
                for cand in (sub, sub / "bin"):
                    if _has_ffmpeg(cand):
                        return str(cand)
        except OSError:
            continue
    return None


def check_ffmpeg(manual=None):
    """Make sure FFmpeg can be used. `manual` = folder chosen by the user (optional)."""
    folder = None
    if manual and manual.strip():
        m = Path(manual.strip())
        for cand in (m, m / "bin"):
            if _has_ffmpeg(cand):
                folder = str(cand)
                break
        if folder is None:
            print("  The FFmpeg folder you chose has no ffmpeg.exe - searching automatically instead.")
    if folder is None:
        folder = find_ffmpeg()

    if folder is None:
        # last resort: a small helper package that brings its own FFmpeg (downloads once)
        try:
            import static_ffmpeg
            static_ffmpeg.add_paths()
            found = shutil.which("ffmpeg")
            if found:
                folder = str(Path(found).parent)
        except Exception:
            pass

    if folder is None:
        sys.exit(
            "FFmpeg not found.\n\n"
            "Easiest fix (no folders needed). Run this once in Command Prompt:\n"
            "    python -m pip install static-ffmpeg\n"
            "then start the downloader again. It fetches FFmpeg by itself.\n\n"
            "Or install it with:  winget install Gyan.FFmpeg"
        )

    global FFMPEG_DIR
    FFMPEG_DIR = folder

    # Put it on PATH for this run so yt-dlp and the thumbnail code can both find it.
    path = os.environ.get("PATH", "")
    if folder not in path.split(os.pathsep):
        os.environ["PATH"] = folder + os.pathsep + path


FFMPEG_DIR = None  # folder with ffmpeg.exe, set by check_ffmpeg()
_HOOK = None      # set by the GUI to receive download progress (file being written)
_PPHOOK = None    # set by the GUI to receive merge/convert steps and final files
_FILE_CB = None   # set by the GUI to be told when a finished file is saved
_LOGGER = None    # set by the GUI to receive yt-dlp messages


def _notify_file(path):
    if _FILE_CB:
        _FILE_CB(path)


def base_opts(outdir: Path, playlist: bool = False) -> dict:
    opts = {
        "outtmpl": str(outdir / "%(title).150B [%(id)s].%(ext)s"),
        "noplaylist": not playlist,
        "windowsfilenames": True,
        "retries": 10,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "ignoreerrors": playlist,
        "continuedl": True,   # resume a half-written .part file if a download was interrupted
        "nopart": False,      # write to a .part file on disk while downloading
    }
    if FFMPEG_DIR:
        opts["ffmpeg_location"] = FFMPEG_DIR   # fixes "ffmpeg is not installed" for zip installs
    if _PPHOOK:
        opts["postprocessor_hooks"] = [_PPHOOK]
    if _HOOK:
        opts["progress_hooks"] = [_HOOK]
    if _LOGGER:
        opts["logger"] = _LOGGER
        opts["noprogress"] = True
    return opts


def get_info(url):
    with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True}) as ydl:
        return ydl.extract_info(url, download=False)


def available_heights(info):
    return sorted(
        {f["height"] for f in info.get("formats", [])
         if f.get("height") and f.get("vcodec") not in (None, "none")}
    )


_CONVERT_CB = None  # set by the GUI to show conversion progress


def _probe(path):
    """Read a media file with ffprobe. Returns a dict or None."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout
        return json.loads(out)
    except Exception:
        return None


def _fps(stream):
    try:
        n, d = stream.get("avg_frame_rate", "0/1").split("/")
        return float(n) / float(d) if float(d) else 0.0
    except Exception:
        return 0.0


def verify_video(path, expected_duration=None, want=None):
    """Print what is really inside the saved file: video track, fps, audio, duration, size."""
    data = _probe(path)
    if not data:
        print("  Could not check the file with ffprobe.")
        return False
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    dur = float(fmt.get("duration") or 0)
    size = int(fmt.get("size") or 0)
    ok = True

    if v is None:
        print("  PROBLEM: this file has NO video track (audio only).")
        ok = False
    else:
        print(f"  Video: {v.get('codec_name')}  {v.get('width')}x{v.get('height')}  @ {_fps(v):.2f} fps")
    if a is None:
        print("  WARNING: this file has no audio track.")
    else:
        print(f"  Audio: {a.get('codec_name')}")

    m, s = divmod(int(dur), 60)
    h, m = divmod(m, 60)
    print(f"  Duration: {h}:{m:02d}:{s:02d}    Size: {size / 1024 ** 3:.2f} GB")
    if expected_duration and abs(dur - expected_duration) > 2:
        print(f"  WARNING: duration is different from the original ({expected_duration:.0f}s).")
        ok = False
    if want and v and v.get("codec_name") != want:
        print(f"  Note: you asked for {want.upper()}, but YouTube does not have it for this "
              f"video/quality, so you got {v.get('codec_name')}.")
    if v and v.get("codec_name") in ("av1", "vp9"):
        print("  Note: AV1/VP9 video can show only sound in the Windows default player. "
              "Play it in VLC, or use the H.264 option.")
    return ok


def convert_video(path, target="h264"):
    """Re-encode for players that cannot show AV1/VP9.
    Near-lossless, same resolution, same frame rate, same duration, no size limit.
    target: 'h264' (plays everywhere) or 'h265' (HEVC, smaller files)."""
    path = Path(path)
    if target == "h265":
        tag, label = "H265", "H.265"
        vargs = ["-c:v", "libx265", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
                 "-tag:v", "hvc1", "-x265-params", "log-level=error"]
    else:
        tag, label = "H264", "H.264"
        vargs = ["-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"]
    out = path.with_name(f"{path.stem} [{tag}].mp4")
    data = _probe(path)
    total = float((data or {}).get("format", {}).get("duration") or 0)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
        "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?", *vargs,
        "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", str(out),
    ]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        if line.startswith("out_time_ms=") and total:
            try:
                sec = int(line.split("=")[1]) / 1_000_000
            except ValueError:
                continue
            pct = max(0.0, min(sec / total * 100, 100.0))
            if _CONVERT_CB:
                _CONVERT_CB(pct, f"Converting to {label}... {pct:.0f}%")
    p.wait()
    if p.returncode != 0 or not out.exists():
        print("  Conversion failed.")
        return None
    _notify_file(out)
    return out


# Codec choices that need NO re-encoding: take that codec straight from YouTube.
CODEC_FILTERS = {
    "vp9": ("[vcodec^=vp9]", "[vcodec^=vp09]"),
    "av1": ("[vcodec^=av01]",),
    "h264": ("[vcodec^=avc]",),
}


def download_video(url, outdir, max_height=4320, playlist=False, codec="original"):
    """codec:
      'original'   best quality YouTube has (VP9 preferred), nothing re-encoded, any size
      'vp9'        VP9 stream (1440p / 4K / 8K), nothing re-encoded
      'av1'        AV1 stream (smaller files), nothing re-encoded
      'h264'       H.264 stream from YouTube (max 1080p), nothing re-encoded
      'convert'    download best, then re-encode to H.264 (near-lossless, plays everywhere)
      'convert265' download best, then re-encode to H.265/HEVC (near-lossless, smaller)"""
    h = max_height
    opts = base_opts(outdir, playlist)

    # Try the wanted codec first; if YouTube does not have it, fall back to the best available.
    parts = [f"bv*[height<={h}]{flt}+ba" for flt in CODEC_FILTERS.get(codec, ())]
    parts += [f"bv*[height<={h}]+ba", f"b[height<={h}]", "b"]
    opts.update({
        "format": "/".join(parts),
        # highest resolution, then highest fps, then VP9 (opens in more players than AV1), AAC audio
        "format_sort": ["res", "fps", "vcodec:vp9", "acodec:aac"],
        "merge_output_format": "mp4",   # video+audio are joined (stream copy), never re-encoded
    })
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    want = codec if codec in CODEC_FILTERS else None
    entries = info.get("entries") if info and "entries" in info else [info]
    for e in entries:
        if not e:
            continue
        try:
            path = e["requested_downloads"][0]["filepath"]
        except (KeyError, IndexError, TypeError):
            continue
        print(f"Checking: {Path(path).name}")
        verify_video(path, e.get("duration"), want)
        if codec in ("convert", "convert265"):
            target = "h265" if codec == "convert265" else "h264"
            print(f"  Converting to {target.upper()} (no size limit, near-lossless). "
                  "This can take a long time for 4K/8K...")
            out = convert_video(path, target)
            if out:
                print(f"Checking: {out.name}")
                verify_video(out, e.get("duration"))


def download_audio(url, outdir, fmt="mp3", playlist=False):
    opts = base_opts(outdir, playlist)
    pp = {"key": "FFmpegExtractAudio", "preferredcodec": fmt}
    if fmt == "mp3":
        pp["preferredquality"] = "320"
    opts.update({"format": "ba/b", "postprocessors": [pp]})
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])


def _fetch(url, dest: Path) -> bool:
    """Download a file; return True on success (False on 404 or other error)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
        if len(data) < 2000:  # tiny placeholder image, not a real thumbnail
            return False
        dest.write_bytes(data)
        return True
    except Exception:
        return False


def _image_size(path: Path):
    """Return (width, height) using ffprobe (installed together with FFmpeg)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        w, h = out.split("x")
        return int(w), int(h)
    except Exception:
        return None


def _save_thumbnail_for_video(video_id, title, outdir: Path) -> bool:
    """Get the highest-quality real thumbnail and make sure it is 16:9 (no black bars)."""
    safe = yt_dlp.utils.sanitize_filename(title or video_id, restricted=False)[:150]
    final = outdir / f"{safe} [{video_id}] thumbnail.jpg"
    tmp = outdir / f".{video_id}_raw.jpg"

    # Best to worst. maxres/hq720 are true 16:9. sd/hq are 4:3 with black bars (fixed below).
    # The small auto-generated frames (1.jpg, 2.jpg, 3.jpg) are never used.
    names = ["maxresdefault", "hq720", "sddefault", "hqdefault"]
    for name in names:
        if not _fetch(f"https://i.ytimg.com/vi/{video_id}/{name}.jpg", tmp):
            continue

        size = _image_size(tmp)
        if size:
            w, h = size
            ratio = w / h
            if abs(ratio - 4 / 3) < 0.05:
                # 4:3 image with black bars top/bottom -> crop to real 16:9 picture
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp),
                     "-vf", "crop=iw:trunc(iw*9/16/2)*2:0:(ih-trunc(iw*9/16/2)*2)/2",
                     "-q:v", "1", str(final)],
                    check=True,
                )
                tmp.unlink(missing_ok=True)
                print(f"  Thumbnail saved ({w}x{h} cropped to 16:9): {final.name}")
                _notify_file(final)
                return True
            print(f"  Thumbnail saved ({w}x{h}): {final.name}")
        else:
            print(f"  Thumbnail saved: {final.name}")
        tmp.replace(final)
        _notify_file(final)
        return True

    tmp.unlink(missing_ok=True)
    return False


def download_thumbnail(url, outdir, playlist=False):
    """Download the highest-quality thumbnail, kept at the correct 16:9 ratio."""
    check_ffmpeg()
    if playlist:
        with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": "in_playlist"}) as ydl:
            data = ydl.extract_info(url, download=False)
        items = [(e["id"], e.get("title")) for e in data.get("entries", []) if e and e.get("id")]
    else:
        info = get_info(url)
        items = [(info["id"], info.get("title"))]

    for vid, title in items:
        ok = _save_thumbnail_for_video(vid, title, outdir)
        if not ok:
            # last resort: whatever yt-dlp reports as the best thumbnail
            try:
                info = get_info(f"https://www.youtube.com/watch?v={vid}")
                safe = yt_dlp.utils.sanitize_filename(info.get("title") or vid)[:150]
                dest = outdir / f"{safe} [{vid}] thumbnail.jpg"
                if info.get("thumbnail") and _fetch(info["thumbnail"], dest):
                    print(f"  Thumbnail saved (fallback): {dest.name}")
                    _notify_file(dest)
                    continue
            except Exception:
                pass
            print(f"  Could not get a thumbnail for {vid}")


# ---------------------------------------------------------------- interactive

def ask(prompt, valid):
    while True:
        ans = input(prompt).strip().lower()
        if ans in valid:
            return ans
        print("  Invalid choice, try again.")


def choose_quality(info):
    have = set(available_heights(info))
    best = max(have) if have else None
    print("\nSelect video quality:")
    for i, (h, label) in enumerate(QUALITIES, 1):
        mark = "available" if h in have else "not available (will use next best below)"
        print(f"  {i}) {label:<18} [{mark}]")
    print(f"  {len(QUALITIES) + 1}) Best available" + (f" ({best}p)" if best else ""))
    valid = {str(i) for i in range(1, len(QUALITIES) + 2)}
    n = int(ask("Your choice: ", valid))
    return 4320 if n == len(QUALITIES) + 1 else QUALITIES[n - 1][0]


def interactive():
    check_ffmpeg()
    outdir = Path("downloads")
    outdir.mkdir(exist_ok=True)

    while True:
        url = input("\nPaste YouTube URL: ").strip()
        if not url:
            continue
        try:
            info = get_info(url)
        except Exception as e:
            print(f"  Could not read that link: {e}")
            continue

        print(f"\nTitle: {info.get('title')}")
        heights = available_heights(info)
        if heights:
            print("Max quality for this video:", f"{max(heights)}p")

        print("\nWhat do you want to download?")
        print("  1) Video (MP4)")
        print("  2) Audio (MP3)")
        print("  3) Audio (WAV)")
        print("  4) Thumbnail (JPG)")
        print("  5) Everything (video + MP3 + thumbnail)")
        choice = ask("Your choice: ", {"1", "2", "3", "4", "5"})

        try:
            if choice == "1":
                download_video(url, outdir, choose_quality(info))
            elif choice == "2":
                download_audio(url, outdir, "mp3")
            elif choice == "3":
                download_audio(url, outdir, "wav")
            elif choice == "4":
                download_thumbnail(url, outdir)
            else:
                download_video(url, outdir, choose_quality(info))
                download_audio(url, outdir, "mp3")
                download_thumbnail(url, outdir)
            print(f"\nDone! Saved in: {outdir.resolve()}")
        except Exception as e:
            print(f"\nDownload failed: {e}\nTry updating:  pip install -U yt-dlp")

        if ask("\nDownload another? (y/n): ", {"y", "n"}) == "n":
            break


# ------------------------------------------------------------------ CLI mode

def cli():
    p = argparse.ArgumentParser(description="YouTube downloader")
    p.add_argument("mode", help="video, audio, thumb, all, formats - or combine with +, e.g. video+thumb, video+audio, audio+thumb")
    p.add_argument("url")
    p.add_argument("-o", "--output", default="downloads")
    p.add_argument("-q", "--quality", type=int, default=4320,
                   help="max height: 144,240,360,480,720,1080,1440,2160 (4K),4320 (8K)")
    p.add_argument("-f", "--format", choices=["mp3", "wav"], default="mp3")
    p.add_argument("-c", "--codec",
                   choices=["original", "vp9", "av1", "h264", "convert", "convert265"],
                   default="original",
                   help="original/vp9/av1/h264 = no re-encode; "
                        "convert = re-encode to H.264; convert265 = re-encode to H.265")
    p.add_argument("--playlist", action="store_true")
    a = p.parse_args()

    if a.mode == "formats":
        info = get_info(a.url)
        print("Title:", info.get("title"))
        print("Available heights:", ", ".join(f"{h}p" for h in reversed(available_heights(info))))
        return

    parts = {"video", "audio", "thumb"} if a.mode == "all" else set(a.mode.lower().split("+"))
    if not parts <= {"video", "audio", "thumb"}:
        sys.exit("mode must be: video, audio, thumb, all, formats - or a combo like video+thumb")

    check_ffmpeg()
    outdir = Path(a.output)
    outdir.mkdir(parents=True, exist_ok=True)
    if "video" in parts:
        download_video(a.url, outdir, a.quality, a.playlist, a.codec)
    if "audio" in parts:
        download_audio(a.url, outdir, a.format, a.playlist)
    if "thumb" in parts:
        download_thumbnail(a.url, outdir, a.playlist)
    print(f"\nDone. Saved in: {outdir.resolve()}")


# ------------------------------------------------------------------------ GUI

def gui():
    global _HOOK, _PPHOOK, _FILE_CB, _LOGGER, _CONVERT_CB
    try:
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        sys.exit("Tkinter is missing. On Linux run:  sudo apt install python3-tk")
    import os
    import queue
    import threading

    root = tk.Tk()
    root.title("YouTube Downloader")
    root.geometry("800x890")
    root.minsize(720, 680)

    q = queue.Queue()
    heights = [h for h, _ in QUALITIES] + [4320]  # last item = "Best available"
    base = Path.home() / "Downloads" / "YouTube"

    url_var = tk.StringVar()
    v_video = tk.BooleanVar(value=True)
    v_mp3 = tk.BooleanVar(value=False)
    v_wav = tk.BooleanVar(value=False)
    v_thumb = tk.BooleanVar(value=False)
    playlist_var = tk.BooleanVar(value=False)
    same_var = tk.BooleanVar(value=True)
    folder_var = tk.StringVar(value=str(base))
    video_var = tk.StringVar(value=str(base / "Video"))
    audio_var = tk.StringVar(value=str(base / "Audio"))
    thumb_var = tk.StringVar(value=str(base / "Thumbnails"))
    ffmpeg_var = tk.StringVar(value=find_ffmpeg() or "")
    title_var = tk.StringVar(value="Paste a link, then press Check (optional) or Download.")
    status_var = tk.StringVar(value="Ready")

    def human(n):
        n = float(n or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024

    # ---- helpers that send messages from the worker thread to the window
    class QWriter:
        def write(self, s):
            if s.strip():
                q.put(("log", s.rstrip()))

        def flush(self):
            pass

    class QLogger:
        def debug(self, m):
            if m.startswith("[download]") and "%" in m:
                return
            q.put(("log", m))

        info = debug

        def warning(self, m):
            q.put(("log", "Warning: " + m))

        def error(self, m):
            q.put(("log", "Error: " + m))

    def hook(d):
        """Called by yt-dlp while a file is being written to disk."""
        info = d.get("info_dict") or {}
        name = Path(d.get("filename") or "").name
        has_v = info.get("vcodec") not in (None, "none")
        has_a = info.get("acodec") not in (None, "none")
        kind = "video stream" if has_v and not has_a else "audio stream" if has_a and not has_v else "file"
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes", 0)
            size = f"{human(done)} / {human(total)}" if total else human(done)
            q.put(("file", (name, size, f"Writing {kind}...", kind)))
            if total:
                pct = done / total * 100
                speed = (d.get("_speed_str") or "").strip()
                eta = (d.get("_eta_str") or "").strip()
                q.put(("progress", (pct, f"Writing {kind}... {pct:.0f}%   {speed}   ETA {eta}")))
        elif d["status"] == "finished":
            q.put(("file", (name, human(d.get("downloaded_bytes")), f"Downloaded {kind}", kind)))
            q.put(("progress", (100, "Processing with FFmpeg...")))

    def pphook(d):
        """Called by yt-dlp when merging / converting starts and finishes."""
        pp = d.get("postprocessor", "")
        if d["status"] == "started":
            q.put(("status", f"Processing: {pp}..."))
        elif d["status"] == "finished" and pp in ("Merger", "ExtractAudio", "MoveFiles"):
            path = (d.get("info_dict") or {}).get("filepath")
            if path:
                q.put(("final", str(path)))

    _HOOK = hook
    _PPHOOK = pphook
    _FILE_CB = lambda p: q.put(("final", str(p)))
    _CONVERT_CB = lambda pct, text: q.put(("progress", (pct, text)))
    _LOGGER = QLogger()

    # ---- layout
    pad = {"padx": 12, "pady": 5}

    top = ttk.LabelFrame(root, text="1. YouTube link")
    top.pack(fill="x", **pad)
    row = ttk.Frame(top)
    row.pack(fill="x", padx=8, pady=8)
    url_entry = ttk.Entry(row, textvariable=url_var)
    url_entry.pack(side="left", fill="x", expand=True)
    paste_btn = ttk.Button(row, text="Paste")
    paste_btn.pack(side="left", padx=(6, 0))
    check_btn = ttk.Button(row, text="Check")
    check_btn.pack(side="left", padx=(6, 0))
    ttk.Label(top, textvariable=title_var, wraplength=720).pack(anchor="w", padx=8, pady=(0, 8))

    mid = ttk.LabelFrame(root, text="2. What to download (tick any combination)")
    mid.pack(fill="x", **pad)
    ticks = ttk.Frame(mid)
    ticks.pack(fill="x", padx=10, pady=(6, 2))
    for text, var in [("Video (MP4)", v_video), ("Audio (MP3)", v_mp3),
                      ("Audio (WAV)", v_wav), ("Thumbnail (JPG, 16:9)", v_thumb)]:
        ttk.Checkbutton(ticks, text=text, variable=var).pack(side="left", padx=(0, 18))

    def preset(video=False, mp3=False, wav=False, thumb=False):
        v_video.set(video)
        v_mp3.set(mp3)
        v_wav.set(wav)
        v_thumb.set(thumb)

    prow = ttk.Frame(mid)
    prow.pack(fill="x", padx=10, pady=(0, 6))
    ttk.Label(prow, text="Quick picks:").pack(side="left")
    for text, kw in [("Video + Thumbnail", dict(video=True, thumb=True)),
                     ("Video + MP3", dict(video=True, mp3=True)),
                     ("MP3 + Thumbnail", dict(mp3=True, thumb=True)),
                     ("Everything", dict(video=True, mp3=True, thumb=True))]:
        ttk.Button(prow, text=text, command=lambda k=kw: preset(**k)).pack(side="left", padx=4)

    qrow = ttk.Frame(mid)
    qrow.pack(fill="x", padx=10, pady=(8, 4))
    ttk.Label(qrow, text="Video quality:").pack(side="left")
    quality = ttk.Combobox(qrow, state="readonly", width=48)
    quality.pack(side="left", padx=8)

    codec_modes = ["original", "vp9", "av1", "h264", "convert", "convert265"]
    crow = ttk.Frame(mid)
    crow.pack(fill="x", padx=10, pady=(0, 4))
    ttk.Label(crow, text="MP4 codec:").pack(side="left")
    codec_box = ttk.Combobox(crow, state="readonly", width=72, values=[
        "Best available - nothing re-encoded, any size (1440p / 4K / 8K OK)",
        "VP9 - nothing re-encoded (1440p / 4K / 8K, plays in VLC + modern players)",
        "AV1 - nothing re-encoded, smaller files (needs AV1 support or VLC)",
        "H.264 from YouTube - nothing re-encoded, plays everywhere (max 1080p)",
        "Convert to H.264 - near-lossless, slow, big file, plays everywhere",
        "Convert to H.265 (HEVC) - near-lossless, slow, smaller than H.264",
    ])
    codec_box.pack(side="left", padx=8)
    codec_box.current(0)

    ttk.Checkbutton(mid, text="Download the whole playlist (if the link has one)",
                    variable=playlist_var).pack(anchor="w", padx=10, pady=(0, 8))

    def refresh_qualities(have=None):
        vals = []
        for h, label in QUALITIES:
            if have is None:
                vals.append(label)
            else:
                vals.append(f"{label}  -  " + ("available" if h in have else "not available (uses next best)"))
        vals.append("Best available (up to 8K)")
        cur = quality.current() if quality.current() >= 0 else len(vals) - 1
        quality["values"] = vals
        quality.current(cur)

    refresh_qualities()

    def on_mode(*_):
        st = "readonly" if v_video.get() else "disabled"
        quality.config(state=st)
        codec_box.config(state=st)

    v_video.trace_add("write", on_mode)
    on_mode()

    # ---- save locations
    dest = ttk.LabelFrame(root, text="3. Save locations")
    dest.pack(fill="x", **pad)

    def browse(var):
        start = var.get() if Path(var.get()).exists() else str(Path.home())
        d = filedialog.askdirectory(initialdir=start)
        if d:
            var.set(d)

    sep_widgets = []

    def folder_row(label, var, separate=False):
        r = ttk.Frame(dest)
        r.pack(fill="x", padx=8, pady=2)
        ttk.Label(r, text=label, width=17).pack(side="left")
        e = ttk.Entry(r, textvariable=var)
        e.pack(side="left", fill="x", expand=True)
        b = ttk.Button(r, text="Browse", command=lambda: browse(var))
        b.pack(side="left", padx=(6, 0))
        if separate:
            sep_widgets.extend([e, b])

    folder_row("All files:", folder_var)
    ttk.Checkbutton(dest, text="Use this one folder for everything",
                    variable=same_var, command=lambda: toggle_same()).pack(anchor="w", padx=8, pady=(2, 2))
    folder_row("Video (MP4):", video_var, True)
    folder_row("Audio (MP3/WAV):", audio_var, True)
    folder_row("Thumbnails:", thumb_var, True)
    folder_row("FFmpeg (optional):", ffmpeg_var)
    ttk.Label(dest, text="FFmpeg is optional here - leave it empty and the script finds FFmpeg by itself. "
                         "Only use Browse if it can't find it.",
              foreground="gray").pack(anchor="w", padx=8, pady=(0, 6))

    def toggle_same():
        for w in sep_widgets:
            w.config(state="disabled" if same_var.get() else "normal")

    toggle_same()

    def get_dirs():
        main = Path(folder_var.get().strip() or str(base))
        if same_var.get():
            return main, main, main

        def pick(v):
            s = v.get().strip()
            return Path(s) if s else main

        return pick(video_var), pick(audio_var), pick(thumb_var)

    # ---- actions + progress
    actions = ttk.Frame(root)
    actions.pack(fill="x", **pad)
    download_btn = ttk.Button(actions, text="Download")
    download_btn.pack(side="left")
    open_btn = ttk.Button(actions, text="Open folder")
    open_btn.pack(side="left", padx=8)

    bar = ttk.Progressbar(root, maximum=100)
    bar.pack(fill="x", padx=12, pady=(4, 0))
    ttk.Label(root, textvariable=status_var).pack(anchor="w", padx=12)

    # ---- live file list (files being written to disk and finished files)
    files_box = ttk.LabelFrame(root, text="Files (live)")
    files_box.pack(fill="x", padx=12, pady=5)
    tree = ttk.Treeview(files_box, columns=("size", "status"), height=4)
    tree.heading("#0", text="File")
    tree.heading("size", text="Size")
    tree.heading("status", text="Status")
    tree.column("#0", width=400)
    tree.column("size", width=130, anchor="e")
    tree.column("status", width=170)
    tree.pack(fill="x", padx=6, pady=6)

    log = ScrolledText(root, height=5, state="disabled", font=("Consolas", 9))
    log.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    rows = {}
    stream_names = set()

    def upsert(name, size, status, kind=""):
        if name in rows and tree.exists(rows[name]):
            tree.item(rows[name], values=(size, status))
        else:
            rows[name] = tree.insert("", "end", text=name, values=(size, status))
        if kind.endswith("stream"):
            stream_names.add(name)
        tree.see(rows[name])

    def final_file(path):
        p = Path(path)
        # the temporary video/audio stream files are gone after merging; remove their rows
        for n in list(stream_names):
            if n in rows and tree.exists(rows[n]):
                tree.delete(rows[n])
            rows.pop(n, None)
        stream_names.clear()
        size = human(p.stat().st_size) if p.exists() else ""
        upsert(p.name, size, "Saved")

    def write_log(text):
        log.config(state="normal")
        log.insert("end", text + "\n")
        log.see("end")
        log.config(state="disabled")

    def set_busy(busy):
        state = "disabled" if busy else "normal"
        download_btn.config(state=state)
        check_btn.config(state=state)

    def do_paste():
        try:
            url_var.set(root.clipboard_get().strip())
        except tk.TclError:
            pass

    def do_open():
        vdir, adir, tdir = get_dirs()
        p = vdir if v_video.get() else adir if (v_mp3.get() or v_wav.get()) else tdir
        p.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(p))
        elif sys.platform == "darwin":
            subprocess.run(["open", str(p)])
        else:
            subprocess.run(["xdg-open", str(p)])

    def check_worker(url):
        try:
            q.put(("info", get_info(url)))
        except Exception as e:
            q.put(("error", f"Could not read that link:\n{e}"))

    def do_check():
        url = url_var.get().strip()
        if not url:
            messagebox.showinfo("YouTube Downloader", "Paste a YouTube link first.")
            return
        set_busy(True)
        status_var.set("Checking link...")
        threading.Thread(target=check_worker, args=(url,), daemon=True).start()

    def work(url, modes, height, vdir, adir, tdir, playlist, ffmpeg_dir, codec="original"):
        old = sys.stdout
        sys.stdout = QWriter()
        try:
            check_ffmpeg(ffmpeg_dir)
            q.put(("log", "FFmpeg OK"))
            if "video" in modes:
                vdir.mkdir(parents=True, exist_ok=True)
                q.put(("status", "Downloading video..."))
                download_video(url, vdir, height, playlist, codec)
            if "mp3" in modes:
                adir.mkdir(parents=True, exist_ok=True)
                q.put(("status", "Downloading audio (MP3)..."))
                download_audio(url, adir, "mp3", playlist)
            if "wav" in modes:
                adir.mkdir(parents=True, exist_ok=True)
                q.put(("status", "Downloading audio (WAV)..."))
                download_audio(url, adir, "wav", playlist)
            if "thumb" in modes:
                tdir.mkdir(parents=True, exist_ok=True)
                q.put(("status", "Downloading thumbnail..."))
                download_thumbnail(url, tdir, playlist)
            q.put(("done", None))
        except SystemExit as e:
            q.put(("error", str(e)))
        except Exception as e:
            q.put(("error", f"{e}\n\nIf this keeps happening, update yt-dlp:\npip install -U yt-dlp"))
        finally:
            sys.stdout = old

    def do_download():
        url = url_var.get().strip()
        if not url:
            messagebox.showinfo("YouTube Downloader", "Paste a YouTube link first.")
            return
        modes = {n for n, v in (("video", v_video), ("mp3", v_mp3),
                                ("wav", v_wav), ("thumb", v_thumb)) if v.get()}
        if not modes:
            messagebox.showinfo("YouTube Downloader", "Tick at least one thing to download.")
            return
        idx = quality.current()
        height = heights[idx] if idx >= 0 else 4320
        vdir, adir, tdir = get_dirs()
        bar["value"] = 0
        set_busy(True)
        status_var.set("Starting...")
        write_log(f"--- {url}")
        threading.Thread(
            target=work,
            args=(url, modes, height, vdir, adir, tdir, playlist_var.get(),
                  ffmpeg_var.get(),
                  codec_modes[codec_box.current()] if codec_box.current() >= 0 else "original"),
            daemon=True,
        ).start()

    paste_btn.config(command=do_paste)
    check_btn.config(command=do_check)
    open_btn.config(command=do_open)
    download_btn.config(command=do_download)

    def poll():
        try:
            while True:
                kind, payload = q.get_nowait()
                if kind == "log":
                    write_log(payload)
                elif kind == "status":
                    status_var.set(payload)
                elif kind == "progress":
                    bar["value"] = payload[0]
                    status_var.set(payload[1])
                elif kind == "file":
                    upsert(*payload)
                elif kind == "final":
                    final_file(payload)
                elif kind == "info":
                    have = {f["height"] for f in payload.get("formats", [])
                            if f.get("height") and f.get("vcodec") not in (None, "none")}
                    top_q = f"{max(have)}p" if have else "unknown"
                    title_var.set(f"{payload.get('title')}   (max quality: {top_q})")
                    refresh_qualities(have)
                    status_var.set("Link OK. Choose what to download.")
                    set_busy(False)
                elif kind == "done":
                    bar["value"] = 100
                    status_var.set("Done! All files saved.")
                    write_log("Done.")
                    set_busy(False)
                elif kind == "error":
                    status_var.set("Error")
                    write_log("ERROR: " + payload)
                    set_busy(False)
                    messagebox.showerror("YouTube Downloader", payload)
        except queue.Empty:
            pass
        root.after(100, poll)

    poll()
    url_entry.focus()
    root.mainloop()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        gui()                      # double-click / plain run opens the window
    elif sys.argv[1] == "--text":
        try:
            interactive()          # old terminal menu
        except KeyboardInterrupt:
            print("\nBye!")
    else:
        cli()                      # command mode