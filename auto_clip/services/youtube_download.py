"""User-initiated yt-dlp imports with managed FFmpeg and validated final media."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from auto_clip.files import require_space, write_json
from auto_clip.services.ingestion import IngestionService, youtube_id
from auto_clip.services.video import probe


class DownloadError(ValueError):
    pass


class QuietLogger:
    # Raw extractor messages may include signed media URLs. Do not persist them.
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


@contextmanager
def download_lock(path):
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise DownloadError("This video is already downloading. If the app previously crashed, remove its .lock file from input_videos after checking no download is running.") from exc
    try:
        os.close(descriptor)
        yield
    finally:
        path.unlink(missing_ok=True)


class YouTubeDownloadService:
    def __init__(self, settings, repository, downloader_factory=None):
        self.settings = settings
        self.repository = repository
        self.downloader_factory = downloader_factory

    def _register(self, path, url, metadata):
        return IngestionService(self.settings, self.repository).import_local(
            path, authorized=True, source_url=url, metadata=metadata)

    def download(self, url, authorized, progress=lambda message, percent=None: None):
        if not authorized:
            raise DownloadError("Confirm permission to download, edit and redistribute this footage")
        video_id = youtube_id(url.strip())
        canonical = f"https://www.youtube.com/watch?v={video_id}"
        settings = self.settings
        folder = settings.input_dir.resolve()
        folder.mkdir(parents=True, exist_ok=True)
        output = folder / f"YouTube-{video_id}.mp4"
        metadata_path = output.with_suffix(".source.json")
        with download_lock(folder / f".{video_id}.lock"):
            if output.exists():
                info = probe(output, settings)
                if not info["audio"]:
                    raise DownloadError("The existing download has no audio; move it out of input_videos before downloading again")
                metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
                progress("Registering existing MP4; no download needed", 100)
                return self._register(output, canonical, metadata)
            for name, binary in (("FFmpeg", settings.ffmpeg), ("FFprobe", settings.ffprobe)):
                if not shutil.which(binary):
                    raise DownloadError(f"{name} is missing. Configure its path before downloading")
            factory = self.downloader_factory
            if factory is None:
                try:
                    from yt_dlp import YoutubeDL
                except ImportError as exc:
                    raise DownloadError("Install requirements.txt to enable YouTube downloads") from exc
                factory = YoutubeDL
            maximum = int(settings.max_import_gb * 1024**3)
            require_space(folder, 0, settings.min_free_gb)
            with tempfile.TemporaryDirectory(prefix=f".{video_id}-", dir=folder) as temporary:
                working = Path(temporary)

                def hook(event):
                    require_space(folder, 0, settings.min_free_gb)
                    # Account for separate video/audio streams, not just a single stream.
                    consumed = sum(p.stat().st_size for p in working.iterdir() if p.is_file())
                    if consumed > maximum:
                        raise DownloadError("Download exceeds MAX_IMPORT_GB")
                    total = event.get("total_bytes") or event.get("total_bytes_estimate")
                    if total and total > maximum:
                        raise DownloadError("Download exceeds MAX_IMPORT_GB")
                    done = event.get("downloaded_bytes", 0)
                    percent = min(99, int(done / total * 100)) if total else None
                    if event.get("status") == "downloading":
                        progress(f"Downloading media: {done / 1024**2:.1f} MB", percent)
                    elif event.get("status") == "finished":
                        # Reserve for merged output and the later managed source copy.
                        require_space(folder, consumed * 2, settings.min_free_gb)
                        progress("Media stream downloaded; preparing merge…", None)

                def match_filter(info, *, incomplete=False):
                    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}:
                        return "Use a finished video or livestream recording"
                    return None

                options = {
                    "format": "bv*+ba/b", "merge_output_format": "mp4", "noplaylist": True,
                    "outtmpl": str(working / "download.%(ext)s"),
                    "ffmpeg_location": str(Path(shutil.which(settings.ffmpeg)).resolve()),
                    "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
                    "progress_hooks": [hook],
                    "postprocessor_hooks": [lambda event: progress("Merging video and audio into MP4…", None)],
                    "match_filter": match_filter, "max_filesize": maximum,
                    "quiet": True, "no_warnings": True, "logger": QuietLogger(),
                    "socket_timeout": 30, "retries": 3, "fragment_retries": 3,
                    "cachedir": str(settings.data_dir / "yt-dlp-cache"),
                    "windowsfilenames": True,
                }
                # Use an installed supported runtime; never alter the user's global PATH.
                runtimes = {name: {"path": shutil.which(name)} for name in ("deno", "node") if shutil.which(name)}
                if runtimes:
                    options["js_runtimes"] = runtimes
                progress("Reading YouTube source information…", None)
                try:
                    with factory(options) as downloader:
                        info = downloader.extract_info(canonical, download=True)
                except DownloadError:
                    raise
                except Exception as exc:
                    raise DownloadError("YouTube download failed. Check the URL and connection, update yt-dlp, and ensure the video is available without restricted access. The app does not bypass access controls.") from exc
                merged = working / "download.mp4"
                if not info or not merged.is_file():
                    raise DownloadError("No completed MP4 was produced. The video may be unavailable, live, or over the size limit")
                media = probe(merged, settings)
                if not media["audio"]:
                    raise DownloadError("The downloaded MP4 has no audio. No incomplete source was imported")
                if merged.stat().st_size > maximum:
                    raise DownloadError("Merged MP4 exceeds MAX_IMPORT_GB")
                # AAC is broadly usable in the local player, including when yt-dlp chose Opus.
                progress("Finalizing MP4 audio…", None)
                ready = working / "ready.mp4"
                require_space(folder, merged.stat().st_size * 2, settings.min_free_gb)
                result = subprocess.run([settings.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                    "-i", str(merged), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(ready)],
                    capture_output=True, timeout=3600)
                if result.returncode:
                    raise DownloadError("FFmpeg could not finalize the downloaded MP4")
                validated = probe(ready, settings)
                if not validated["audio"] or abs(validated["duration"]-media["duration"]) > 1:
                    raise DownloadError("The merged MP4 failed audio or duration validation")
                if ready.stat().st_size > maximum:
                    raise DownloadError("Final MP4 exceeds MAX_IMPORT_GB")
                metadata = {"title": info.get("title") or video_id,
                            "channel": info.get("channel") or info.get("uploader"), "source_url": canonical}
                write_json(metadata_path, metadata)
                ready.replace(output)
            progress("Importing MP4 into the video library…", 100)
            return self._register(output, canonical, metadata)
