from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
 id TEXT PRIMARY KEY, source_url TEXT, video_id TEXT, title TEXT NOT NULL,
 channel TEXT, local_path TEXT NOT NULL, duration REAL NOT NULL CHECK(duration > 0),
 authorized INTEGER NOT NULL CHECK(authorized = 1), transcript_path TEXT,
 status TEXT NOT NULL DEFAULT 'imported', error TEXT,
 project_deleted INTEGER NOT NULL DEFAULT 0, project_name TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS clips (
 id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
 start REAL NOT NULL CHECK(start >= 0), end REAL NOT NULL CHECK(end > start),
 score INTEGER NOT NULL CHECK(score BETWEEN 0 AND 100), payload TEXT NOT NULL,
 approval TEXT NOT NULL DEFAULT 'generated' CHECK(approval IN ('generated','selected','rejected')),
 render_status TEXT NOT NULL DEFAULT 'pending', output_path TEXT, render_key TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 modified_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 UNIQUE(source_id, start, end)
);
CREATE INDEX IF NOT EXISTS clips_source_idx ON clips(source_id);
CREATE TABLE IF NOT EXISTS clip_settings (
 clip_id TEXT PRIMARY KEY REFERENCES clips(id) ON DELETE CASCADE,
 settings TEXT NOT NULL DEFAULT '{}', upload_approved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS uploads (
 id INTEGER PRIMARY KEY, clip_id TEXT NOT NULL REFERENCES clips(id),
 youtube_id TEXT UNIQUE, youtube_url TEXT, status TEXT NOT NULL,
 privacy TEXT NOT NULL DEFAULT 'private', error TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS crop_presets (
 creator TEXT NOT NULL, name TEXT NOT NULL, framing TEXT NOT NULL,
 PRIMARY KEY(creator, name)
);
CREATE TABLE IF NOT EXISTS app_preferences (
 key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clip_feedback (
 id INTEGER PRIMARY KEY, clip_id TEXT NOT NULL REFERENCES clips(id),
 label TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', modes TEXT NOT NULL, creator TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS feedback_creator_idx ON clip_feedback(creator);
CREATE TABLE IF NOT EXISTS analysis_runs (
 id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), report TEXT NOT NULL, clip_ids TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""


class Repository:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            source_columns = {row["name"] for row in db.execute("PRAGMA table_info(sources)")}
            for column, declaration in (("project_deleted", "INTEGER NOT NULL DEFAULT 0"), ("project_name", "TEXT")):
                if column not in source_columns:
                    db.execute(f"ALTER TABLE sources ADD COLUMN {column} {declaration}")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(clips)")}
            for column, declaration in (("origin", "TEXT NOT NULL DEFAULT 'legacy'"), ("selection_options", "TEXT"), ("prompt_version", "TEXT"),
                                        ("deleted", "INTEGER NOT NULL DEFAULT 0"), ("previous_approval", "TEXT")):
                if column not in columns:
                    db.execute(f"ALTER TABLE clips ADD COLUMN {column} {declaration}")
            # No local worker survives a process restart. Keep finished artifacts.
            db.execute("UPDATE sources SET status='interrupted' WHERE status IN ('transcribing','analyzing')")
            db.execute("UPDATE clips SET render_status='interrupted' WHERE render_status='rendering'")

    @contextmanager
    def connect(self):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def source(self, source_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown source ID")
            return dict(row)

    def sources(self, include_deleted=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM sources WHERE project_deleted=0 OR ? ORDER BY created_at DESC", (include_deleted,))]

    def add_source(self, **values):
        with self.connect() as db:
            db.execute("""INSERT INTO sources(id,source_url,video_id,title,channel,local_path,duration,authorized)
                VALUES(:id,:source_url,:video_id,:title,:channel,:local_path,:duration,1)
                ON CONFLICT(id) DO UPDATE SET project_deleted=0""", values)
        return self.source(values["id"])

    def name_project(self, source_id, name):
        self.source(source_id)
        name = name.strip()
        if len(name) > 120:
            raise ValueError("Project names must be 120 characters or fewer")
        with self.connect() as db:
            db.execute("UPDATE sources SET project_name=? WHERE id=?", (name or None, source_id))

    def require_active_project(self, source_id):
        if self.source(source_id)["project_deleted"]:
            raise ValueError("Restore this project from Project Trash before processing or editing it")

    def trash_project(self, source_id):
        self.source(source_id)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            source = db.execute("SELECT status FROM sources WHERE id=?", (source_id,)).fetchone()
            rendering = db.execute("SELECT 1 FROM clips WHERE source_id=? AND render_status='rendering' LIMIT 1", (source_id,)).fetchone()
            if source["status"] in ("transcribing", "analyzing") or rendering:
                raise ValueError("Wait for this project's processing to finish before deleting it")
            db.execute("UPDATE sources SET project_deleted=1 WHERE id=?", (source_id,))
            db.execute("UPDATE clip_settings SET upload_approved=0 WHERE clip_id IN (SELECT id FROM clips WHERE source_id=?)", (source_id,))

    def restore_project(self, source_id):
        self.source(source_id)
        with self.connect() as db:
            db.execute("UPDATE sources SET project_deleted=0 WHERE id=?", (source_id,))

    def source_status(self, source_id, status, error=None, transcript_path=None):
        if status in ("transcribing", "analyzing"):
            self.require_active_project(source_id)
        with self.connect() as db:
            db.execute("UPDATE sources SET status=?,error=?,transcript_path=COALESCE(?,transcript_path) WHERE id=?",
                       (status, error, transcript_path, source_id))

    def save_candidates(self, source_id, candidates, options=None, prompt_version=None):
        from auto_clip.files import cache_key
        from auto_clip.services.selection import duration_valid
        source = self.source(source_id)
        self.require_active_project(source_id)
        if options and any(not duration_valid(clip.start, clip.end, options, source["duration"]) for clip in candidates):
            raise ValueError("AI candidate violates the persisted duration policy; no candidates saved")
        with self.connect() as db:
            for clip in candidates:
                clip_id = cache_key([source_id, float(clip.start), float(clip.end)])[:24]
                db.execute("""INSERT INTO clips(id,source_id,start,end,score,payload) VALUES(?,?,?,?,?,?)
                    ON CONFLICT(source_id,start,end) DO NOTHING""",
                           (clip_id, source_id, clip.start, clip.end, clip.score, clip.model_dump_json()))
                # An existing interval may have an older ID; keep its decisions/settings.
                clip_id = db.execute("SELECT id FROM clips WHERE source_id=? AND start=? AND end=?",
                                     (source_id, clip.start, clip.end)).fetchone()["id"]
                if options:
                    db.execute("""UPDATE clips SET origin='ai',selection_options=?,prompt_version=?,score=?,payload=? WHERE id=?""",
                        (options.model_dump_json(), prompt_version, clip.score, clip.model_dump_json(), clip_id))
                else:
                    db.execute("UPDATE clips SET origin='manual' WHERE id=? AND origin='legacy'", (clip_id,))
                branding = db.execute("SELECT value FROM app_preferences WHERE key='default_branding'").fetchone()
                defaults = {"watermark": json.loads(branding[0])} if branding else {}
                db.execute("INSERT OR IGNORE INTO clip_settings(clip_id,settings) VALUES(?,?)", (clip_id, json.dumps(defaults)))

    def clips(self, source_id=None, include_deleted=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT * FROM clips WHERE (? IS NULL OR source_id=?) AND (deleted=0 OR ?)
                   AND (? OR source_id IN (SELECT id FROM sources WHERE project_deleted=0)) ORDER BY score DESC""",
                (source_id, source_id, include_deleted, include_deleted))]

    def clip(self, clip_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown clip ID")
            return dict(row)

    def decide(self, clip_id, approval):
        self.require_active_project(self.clip(clip_id)["source_id"])
        if approval not in {"selected", "rejected", "generated"}:
            raise ValueError("Unknown approval status")
        if self.clip(clip_id)["deleted"]:
            raise ValueError("Restore this clip from Trash before keeping or rendering it")
        with self.connect() as db:
            db.execute("UPDATE clips SET approval=?,modified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                       (approval, clip_id))
            db.execute("UPDATE clip_settings SET upload_approved=0 WHERE clip_id=?", (clip_id,))

    def trash_clip(self, clip_id):
        self.clip(clip_id)
        with self.connect() as db:
            db.execute("""UPDATE clips SET previous_approval=approval,approval='rejected',deleted=1,
                modified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND deleted=0""", (clip_id,))
            db.execute("UPDATE clip_settings SET upload_approved=0 WHERE clip_id=?", (clip_id,))

    def restore_clip(self, clip_id):
        self.clip(clip_id)
        with self.connect() as db:
            db.execute("""UPDATE clips SET approval=COALESCE(previous_approval,'generated'),previous_approval=NULL,deleted=0,
                modified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND deleted=1""", (clip_id,))
            db.execute("UPDATE clip_settings SET upload_approved=0 WHERE clip_id=?", (clip_id,))

    def render_status(self, clip_id, status, output=None, key=None):
        with self.connect() as db:
            db.execute("UPDATE clips SET render_status=?,output_path=?,render_key=? WHERE id=?",
                       (status, output, key, clip_id))

    def editor_settings(self, clip_id):
        from auto_clip.framing import EditorSettings
        self.clip(clip_id)
        with self.connect() as db:
            row = db.execute("SELECT settings FROM clip_settings WHERE clip_id=?", (clip_id,)).fetchone()
            # Read only editor-owned fields; preserve any unrelated settings on save.
            data = json.loads(row[0]) if row else {}
            return EditorSettings.model_validate({k: data[k] for k in ("framing", "captions", "watermark") if k in data})

    def save_editor_settings(self, clip_id, settings):
        self.require_active_project(self.clip(clip_id)["source_id"])
        from auto_clip.framing import EditorSettings
        settings = EditorSettings.model_validate(settings)
        previous = self.editor_settings(clip_id)
        if previous == settings:
            return
        with self.connect() as db:
            row = db.execute("SELECT settings FROM clip_settings WHERE clip_id=?", (clip_id,)).fetchone()
            data = json.loads(row[0]) if row else {}
            data.update(settings.model_dump())
            db.execute("""INSERT INTO clip_settings(clip_id,settings,upload_approved) VALUES(?,?,0)
                ON CONFLICT(clip_id) DO UPDATE SET settings=excluded.settings,upload_approved=0""",
                (clip_id, json.dumps(data)))
            db.execute("""UPDATE clips SET render_status='pending',output_path=NULL,render_key=NULL,
                modified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?""", (clip_id,))

    def save_preset(self, creator, name, framing):
        from auto_clip.framing import Framing
        creator, name = creator.strip(), name.strip()
        if not creator or not name or len(creator) > 200 or len(name) > 200:
            raise ValueError("Enter a creator and preset name of 1–200 characters")
        framing = Framing.model_validate(framing)
        with self.connect() as db:
            db.execute("""INSERT INTO crop_presets(creator,name,framing) VALUES(?,?,?)
                ON CONFLICT(creator,name) DO UPDATE SET framing=excluded.framing""",
                (creator, name, framing.model_dump_json()))

    def presets(self, creator):
        from auto_clip.framing import Framing
        with self.connect() as db:
            return {row["name"]: Framing.model_validate_json(row["framing"]) for row in
                    db.execute("SELECT name,framing FROM crop_presets WHERE creator=? ORDER BY name", (creator.strip(),))}

    def preset_creators(self):
        with self.connect() as db:
            return [row[0] for row in db.execute("SELECT DISTINCT creator FROM crop_presets ORDER BY creator")]

    def preference(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM app_preferences WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_preference(self, key, value):
        with self.connect() as db:
            db.execute("INSERT INTO app_preferences(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, json.dumps(value)))

    def save_clip_edits(self, clip_id, editor, *, start, end, title, description, hashtags):
        """Save a complete editor draft atomically; only media changes invalidate renders."""
        from auto_clip.framing import EditorSettings
        from auto_clip.models import Candidate, SelectionOptions
        from auto_clip.services.selection import duration_valid
        clip = self.clip(clip_id)
        self.require_active_project(clip["source_id"])
        source = self.source(clip["source_id"])
        if clip["deleted"]:
            raise ValueError("Restore this clip from Trash before editing")
        editor = EditorSettings.model_validate(editor)
        if not title.strip() or len(title) > 100:
            raise ValueError("Enter a title of 1–100 characters")
        if not 0 <= start < end <= source["duration"]:
            raise ValueError("Choose a trim interval inside the source video")
        if clip["origin"] == "ai" and not duration_valid(start, end,
                SelectionOptions.model_validate_json(clip["selection_options"]), source["duration"]):
            raise ValueError("Trim must respect this AI clip's saved duration limits")
        payload = json.loads(clip["payload"])
        payload.update(start=start, end=end, title=title.strip(), description=description, hashtags=hashtags)
        Candidate.model_validate(payload)
        media_changed = (start, end) != (clip["start"], clip["end"]) or editor != self.editor_settings(clip_id)
        metadata_changed = payload != json.loads(clip["payload"])
        if not media_changed and not metadata_changed:
            return
        try:
            with self.connect() as db:
                row = db.execute("SELECT settings FROM clip_settings WHERE clip_id=?", (clip_id,)).fetchone()
                data = json.loads(row[0]) if row else {}
                data.update(editor.model_dump())
                db.execute("UPDATE clips SET start=?,end=?,payload=?,modified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                           (start, end, json.dumps(payload), clip_id))
                db.execute("INSERT INTO clip_settings(clip_id,settings,upload_approved) VALUES(?,?,0) ON CONFLICT(clip_id) DO UPDATE SET settings=excluded.settings,upload_approved=0",
                           (clip_id, json.dumps(data)))
                if media_changed:
                    db.execute("UPDATE clips SET render_status='pending',output_path=NULL,render_key=NULL WHERE id=?", (clip_id,))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Another clip already uses this exact interval; choose different trim points") from exc

    def publishing_approved(self, clip_id):
        with self.connect() as db:
            row = db.execute("SELECT upload_approved FROM clip_settings WHERE clip_id=?", (clip_id,)).fetchone()
            return bool(row and row[0])

    def approve_publishing(self, clip_id):
        clip = self.clip(clip_id)
        self.require_active_project(clip["source_id"])
        if (clip["deleted"] or clip["approval"] != "selected" or clip["render_status"] != "rendered"
                or not clip["output_path"] or not Path(clip["output_path"]).is_file()):
            raise ValueError("Keep and render the current clip before final approval")
        with self.connect() as db:
            db.execute("UPDATE clip_settings SET upload_approved=1 WHERE clip_id=?", (clip_id,))

    def set_source_creator(self, source_id, creator):
        self.source(source_id)
        creator = creator.strip()
        if not creator or len(creator) > 200:
            raise ValueError("Enter a creator of 1–200 characters")
        with self.connect() as db:
            db.execute("UPDATE sources SET channel=? WHERE id=?", (creator, source_id))

    def record_analysis(self, source_id, report, clip_ids):
        from uuid import uuid4
        with self.connect() as db:
            db.execute("INSERT INTO analysis_runs(id,source_id,report,clip_ids) VALUES(?,?,?,?)",
                       (uuid4().hex, source_id, json.dumps(report), json.dumps(clip_ids)))

    def analysis_runs(self, source_id):
        with self.connect() as db:
            return [{**dict(row), "report": json.loads(row["report"]), "clip_ids": json.loads(row["clip_ids"])}
                    for row in db.execute("SELECT * FROM analysis_runs WHERE source_id=? ORDER BY created_at DESC", (source_id,))]

    def add_feedback(self, clip_id, label, note="", modes=None):
        from pydantic import TypeAdapter
        from auto_clip.models import FeedbackLabel, SelectionOptions
        label = TypeAdapter(FeedbackLabel).validate_python(label)
        clip = self.clip(clip_id)
        source = self.source(clip["source_id"])
        stored_options = SelectionOptions.model_validate_json(clip["selection_options"]) if clip["selection_options"] else None
        modes = stored_options.modes if stored_options else (modes or [])
        if len(note) > 1000:
            raise ValueError("Feedback notes must be at most 1000 characters")
        with self.connect() as db:
            db.execute("INSERT INTO clip_feedback(clip_id,label,note,modes,creator) VALUES(?,?,?,?,?)",
                       (clip_id, label, note, json.dumps(modes), source["channel"]))

    def feedback_summary(self, modes, creator=None):
        with self.connect() as db:
            rows = db.execute("SELECT label,note,modes,creator,clip_id FROM clip_feedback ORDER BY id DESC LIMIT 200").fetchall()
        # Use only the most recent decision per clip, and transfer counts rather
        # than arbitrary notes or quotes into future requests.
        mode_counts, creator_counts, seen = {}, {}, set()
        for row in rows:
            if row["clip_id"] in seen:
                continue
            seen.add(row["clip_id"])
            if set(json.loads(row["modes"])) & set(modes):
                mode_counts[row["label"]] = mode_counts.get(row["label"], 0)+1
            if creator and row["creator"] == creator:
                creator_counts[row["label"]] = creator_counts.get(row["label"], 0)+1
        return {"same_modes": mode_counts, "same_creator": creator_counts} if mode_counts or creator_counts else {}

    def feedback_for_clips(self, clip_ids):
        if not clip_ids:
            return {}
        with self.connect() as db:
            rows = db.execute(f"SELECT clip_id,label FROM clip_feedback WHERE clip_id IN ({','.join('?' for _ in clip_ids)}) ORDER BY id DESC", clip_ids).fetchall()
        result = {}
        for row in rows:
            result.setdefault(row["clip_id"], row["label"])
        return result
