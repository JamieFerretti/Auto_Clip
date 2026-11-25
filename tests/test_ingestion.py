from pathlib import Path
from unittest.mock import patch

import pytest

from auto_clip.database import Repository
from auto_clip.services.ingestion import IngestionService, youtube_id


@pytest.mark.parametrize("url", ["https://youtu.be/abcdefghijk?t=3", "https://www.youtube.com/watch?v=abcdefghijk",
    "https://youtube.com/shorts/abcdefghijk", "https://youtube.com/live/abcdefghijk"])
def test_youtube_id(url):
    assert youtube_id(url) == "abcdefghijk"


@pytest.mark.parametrize("url", ["https://youtube.com.evil.example/watch?v=abcdefghijk", "file:///abcdefghijk",
    "https://youtu.be/short", "https://evil.example/abcdefghijk", "https://user@youtube.com/watch?v=abcdefghijk"])
def test_rejects_invalid_youtube_url(url):
    with pytest.raises(ValueError):
        youtube_id(url)


def test_authorization_and_duplicate_import(settings, tmp_path):
    repo = Repository(settings.data_dir / "test.sqlite3")
    service = IngestionService(settings, repo)
    source = tmp_path / "source.mp4"
    source.write_bytes(b"test video")
    with pytest.raises(ValueError, match="permission"):
        service.import_local(source, False)
    with patch("auto_clip.services.ingestion.probe", return_value={"duration": 60}):
        first = service.import_local(source, True)
        second = service.import_local(source, True)
    assert first["id"] == second["id"]
    assert len(repo.sources()) == 1
    assert Path(first["local_path"]).read_bytes() == b"test video"
    assert source.read_bytes() == b"test video"


@pytest.mark.parametrize("url", ["http://example.org/video.mp4", "https://www.youtube.com/watch?v=abcdefghijk",
    "https://x.googlevideo.com/video.mp4", "https://example.org/page"])
def test_rejects_non_direct_media_urls(settings, url):
    service = IngestionService(settings, Repository(settings.data_dir / "test.sqlite3"))
    with pytest.raises(ValueError):
        service.import_direct(url, True)
