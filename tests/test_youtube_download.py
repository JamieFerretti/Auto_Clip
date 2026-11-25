from pathlib import Path
from unittest.mock import Mock
import json
import shutil
import subprocess

import pytest

from auto_clip.database import Repository
from auto_clip.services.youtube_download import DownloadError, YouTubeDownloadService
from auto_clip.services.video import probe
from auto_clip.ui.import_video import DownloadJob
from test_video_integration import media_settings, make_video

URL = "https://www.youtube.com/watch?v=abcdefghijk&list=ignored"


@pytest.fixture
def repository(settings):
    return Repository(settings.data_dir / "test.sqlite3")


def fake_downloader(video, calls):
    class Fake:
        def __init__(self, options):
            self.options = options
            calls.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download):
            assert url == "https://www.youtube.com/watch?v=abcdefghijk"
            assert download is True
            destination = Path(self.options["outtmpl"].replace("%(ext)s", "mp4"))
            shutil.copyfile(video, destination)
            for hook in self.options["progress_hooks"]:
                hook({"status": "downloading", "downloaded_bytes": 500, "total_bytes": 1000})
                hook({"status": "finished", "downloaded_bytes": 1000})
            return {"title": "Test recording", "channel": "Test creator"}

    return Fake


def test_permission_and_url_checked_before_downloader(settings, repository):
    factory = Mock()
    service = YouTubeDownloadService(settings, repository, factory)
    with pytest.raises(DownloadError, match="permission"):
        service.download(URL, False)
    with pytest.raises(ValueError, match="valid YouTube"):
        service.download("https://youtube.com.evil.example/watch?v=abcdefghijk", True)
    factory.assert_not_called()


def test_download_finalizes_real_mp4_imports_and_reuses_cache(media_settings, repository, tmp_path):
    video = tmp_path / "fixture.mp4"
    make_video(video, media_settings)
    calls, messages = [], []
    service = YouTubeDownloadService(media_settings, repository, fake_downloader(video, calls))
    source = service.download(URL, True, lambda message, percent=None: messages.append((message, percent)))
    final = media_settings.input_dir / "YouTube-abcdefghijk.mp4"
    assert final.exists()
    assert probe(final, media_settings)["audio"]
    assert source["title"] == "Test recording" and source["channel"] == "Test creator"
    assert Path(source["local_path"]).exists()
    assert calls[0]["format"] == "bv*+ba/b"
    assert calls[0]["merge_output_format"] == "mp4" and calls[0]["noplaylist"] is True
    assert Path(calls[0]["ffmpeg_location"]).is_file()
    assert any(percent == 50 for _, percent in messages)
    assert not list(media_settings.input_dir.glob("*.lock"))
    assert not any(p.is_dir() for p in media_settings.input_dir.iterdir())
    metadata = json.loads(final.with_suffix(".source.json").read_text(encoding="utf-8"))
    assert set(metadata) == {"title", "channel", "source_url"}
    assert service.download(URL, True)["id"] == source["id"]
    assert len(calls) == 1 and len(repository.sources()) == 1


def test_size_limit_stops_download_and_cleans_staging(media_settings, repository, tmp_path):
    video = tmp_path / "fixture.mp4"
    make_video(video, media_settings)
    media_settings.max_import_gb = 1 / 1024**3
    service = YouTubeDownloadService(media_settings, repository, fake_downloader(video, []))
    with pytest.raises(DownloadError, match="MAX_IMPORT_GB"):
        service.download(URL, True)
    assert not list(media_settings.input_dir.iterdir())
    assert repository.sources() == []


def test_failed_download_does_not_register_or_expose_raw_exception(media_settings, repository):
    factory = Mock()
    factory.return_value.__enter__ = Mock(side_effect=RuntimeError("signed secret URL"))
    factory.return_value.__exit__ = Mock()
    with pytest.raises(DownloadError) as caught:
        YouTubeDownloadService(media_settings, repository, factory).download(URL, True)
    assert "signed secret" not in str(caught.value)
    assert repository.sources() == [] and not list(media_settings.input_dir.iterdir())


def test_duplicate_job_lock_is_respected(settings, repository):
    (settings.input_dir / ".abcdefghijk.lock").touch()
    with pytest.raises(DownloadError, match="already downloading"):
        YouTubeDownloadService(settings, repository, Mock()).download(URL, True)


def test_background_job_propagates_result_and_progress():
    def download(url, authorized, progress):
        progress("Merging", 80)
        return {"id": "source-id"}

    job = DownloadJob(Mock(download=download), URL, True)
    assert job.future.result(timeout=5) == {"id": "source-id"}
    assert job.status() == ("Merging", 80)


def test_real_ytdlp_separate_stream_merge_without_network(media_settings, repository, tmp_path):
    from yt_dlp import YoutubeDL

    fixture = tmp_path / "original.mp4"
    video, audio = tmp_path / "video.mp4", tmp_path / "audio.m4a"
    make_video(fixture, media_settings)
    subprocess.run([media_settings.ffmpeg, "-v", "error", "-i", str(fixture), "-an", "-c:v", "copy", str(video)], check=True)
    subprocess.run([media_settings.ffmpeg, "-v", "error", "-i", str(fixture), "-vn", "-c:a", "copy", str(audio)], check=True)

    class LocalFixtureDownloader(YoutubeDL):
        def __init__(self, options):
            super().__init__({**options, "enable_file_urls": True})

        def extract_info(self, url, download=True):
            # Keep the real yt-dlp selection, download hooks and FFmpeg postprocessors.
            # Only source extraction is replaced with local fixture URLs for this test.
            return self.process_ie_result({"id": "abcdefghijk", "title": "Local split streams", "channel": "Fixture",
                "formats": [
                    {"format_id": "audio", "url": audio.as_uri(), "ext": "m4a", "vcodec": "none", "acodec": "aac"},
                    {"format_id": "video", "url": video.as_uri(), "ext": "mp4", "vcodec": "h264", "acodec": "none", "width": 640, "height": 360},
                ]}, download=download)

    source = YouTubeDownloadService(media_settings, repository, LocalFixtureDownloader).download(URL, True)
    output = media_settings.input_dir / "YouTube-abcdefghijk.mp4"
    assert output.exists() and probe(output, media_settings)["audio"]
    assert source["title"] == "Local split streams"
