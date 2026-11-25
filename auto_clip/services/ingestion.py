from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import parse_qs, urlparse

import httpx

from auto_clip.files import file_hash, require_space
from auto_clip.services.video import probe

EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


def youtube_id(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
        raise ValueError("Use a valid YouTube HTTP(S) URL")
    host = (parsed.hostname or "").lower()
    if host == "youtu.be":
        video_id = parsed.path.strip("/")
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        parts = parsed.path.strip("/").split("/")
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in {"shorts", "embed", "live"}:
            video_id = parts[1]
        else:
            video_id = ""
    else:
        video_id = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("The URL does not contain a valid YouTube video ID")
    return video_id


def source_info(url: str):
    video_id = youtube_id(url)
    canonical = f"https://www.youtube.com/watch?v={video_id}"
    metadata = {"video_id": video_id, "url": canonical, "title": None, "channel": None,
                "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}
    try:
        response = httpx.get("https://www.youtube.com/oembed", params={"url": canonical, "format": "json"}, timeout=15)
        response.raise_for_status()
        data = response.json()
        metadata.update(title=data.get("title"), channel=data.get("author_name"))
    except (httpx.HTTPError, ValueError):
        metadata["warning"] = "Metadata unavailable; source ID is still usable. Duration is read from imported footage."
    return metadata


class IngestionService:
    def __init__(self, settings, repository):
        self.settings, self.repository = settings, repository

    def import_local(self, path: Path, authorized: bool, source_url=None, metadata=None):
        if not authorized:
            raise ValueError("Confirm permission to edit and redistribute this footage")
        if source_url:
            youtube_id(source_url)
        path = path.expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            raise ValueError("Choose an MP4, MOV, MKV, or WebM file")
        if path.stat().st_size > self.settings.max_import_gb * 1024**3:
            raise ValueError("Source exceeds MAX_IMPORT_GB")
        info = probe(path, self.settings)
        digest = file_hash(path)
        target = self.settings.data_dir / "sources" / (digest + path.suffix.lower())
        if not target.exists():
            require_space(target.parent, path.stat().st_size, self.settings.min_free_gb)
            fd, name = tempfile.mkstemp(dir=target.parent, suffix=".part")
            import os
            os.close(fd)
            temporary = Path(name)
            try:
                shutil.copyfile(path, temporary)
                if file_hash(temporary) != digest:
                    raise ValueError("Source changed while importing; retry after the file stops changing")
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        metadata = metadata or {}
        return self.repository.add_source(id=digest, source_url=source_url,
            video_id=youtube_id(source_url) if source_url else None,
            title=metadata.get("title") or path.stem, channel=metadata.get("channel"),
            local_path=str(target), duration=info["duration"])

    def import_direct(self, url: str, authorized: bool, source_url=None, metadata=None, progress=print):
        if not authorized:
            raise ValueError("Confirm permission to edit and redistribute this footage")
        parsed = urlparse(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.hostname.lower() in {"youtu.be", "youtube.com"}
                or parsed.hostname.lower().endswith((".youtube.com", ".googlevideo.com"))):
            raise ValueError("Provide an authorized HTTPS direct media URL, not a YouTube playback URL")
        suffix = Path(parsed.path).suffix.lower()
        if suffix not in EXTENSIONS:
            raise ValueError("The direct URL must point to an MP4, MOV, MKV, or WebM file")
        fd, name = tempfile.mkstemp(dir=self.settings.data_dir / "sources", suffix=suffix)
        import os
        os.close(fd)
        temporary = Path(name)
        try:
            # Redirects are intentionally disabled; use the final creator-provided media URL.
            with httpx.stream("GET", url, timeout=60, follow_redirects=False) as response:
                response.raise_for_status()
                if response.is_redirect:
                    raise ValueError("Use the final direct media URL; redirects are not followed")
                maximum = int(self.settings.max_import_gb * 1024**3)
                expected = int(response.headers.get("content-length", 0))
                if expected > maximum:
                    raise ValueError("Download exceeds MAX_IMPORT_GB")
                require_space(temporary.parent, expected * 2, self.settings.min_free_gb)
                total = 0
                with temporary.open("wb") as handle:
                    for chunk in response.iter_bytes(1024 * 1024):
                        total += len(chunk)
                        if total > maximum:
                            raise ValueError("Download exceeds MAX_IMPORT_GB")
                        require_space(temporary.parent, len(chunk), self.settings.min_free_gb)
                        handle.write(chunk)
                        progress(f"Downloaded {total // (1024*1024)} MB")
            return self.import_local(temporary, authorized, source_url, metadata)
        finally:
            temporary.unlink(missing_ok=True)
