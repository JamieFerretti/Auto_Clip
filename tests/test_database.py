import sqlite3

import pytest

from auto_clip.database import Repository


def test_decisions_survive_restart_without_duplicate_candidates(settings, candidate):
    path = settings.data_dir / "test.sqlite3"
    repo = Repository(path)
    repo.add_source(id="s", source_url=None, video_id=None, title="source", channel=None,
                    local_path="source.mp4", duration=180)
    repo.save_candidates("s", [candidate])
    clip = repo.clips()[0]
    repo.decide(clip["id"], "selected")
    repo.save_candidates("s", [candidate])
    restarted = Repository(path)
    assert len(restarted.clips()) == 1
    assert restarted.clips()[0]["approval"] == "selected"
    restarted.decide(clip["id"], "rejected")
    restarted.decide(clip["id"], "generated")
    assert restarted.clip(clip["id"])["approval"] == "generated"
    with restarted.connect() as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO clip_settings(clip_id) VALUES('missing')")


def test_interrupted_jobs_are_recoverable(settings):
    path = settings.data_dir / "test.sqlite3"
    repo = Repository(path)
    repo.add_source(id="s", source_url=None, video_id=None, title="s", channel=None,
                    local_path="s.mp4", duration=1)
    repo.source_status("s", "transcribing")
    assert Repository(path).source("s")["status"] == "interrupted"


def test_duplicate_interval_reuses_existing_id_and_settings(settings, candidate):
    repo = Repository(settings.data_dir / "test.sqlite3")
    repo.add_source(id="s", source_url=None, video_id=None, title="source", channel=None,
                    local_path="source.mp4", duration=180)
    repo.save_candidates("s", [candidate])
    original = repo.clips()[0]
    with repo.connect() as db:
        # Simulate a row created by a previous version with a different ID scheme.
        db.execute("DELETE FROM clip_settings WHERE clip_id=?", (original["id"],))
        db.execute("UPDATE clips SET id='older-id',approval='rejected' WHERE id=?", (original["id"],))
    repo.save_candidates("s", [candidate.model_copy(update={"start": int(candidate.start), "end": int(candidate.end)})])
    assert len(repo.clips()) == 1
    assert repo.clips()[0]["id"] == "older-id"
    assert repo.clips()[0]["approval"] == "rejected"
    assert repo.editor_settings("older-id")
