"""Project library, ingestion, candidate discovery, review and settings views."""
import json
from pathlib import Path
import subprocess

import streamlit as st

from auto_clip.config import Settings, PREFERENCE_FIELDS
from auto_clip.framing import Watermark
from auto_clip.models import FeedbackLabel
from typing import get_args
from auto_clip.ui.ai_clips import ai_panel, analysis_status, evaluation_panel
from auto_clip.ui.import_video import import_panel, download_status
from auto_clip.ui.presets import branding_presets
from auto_clip.ui.spending import spending_panel
from auto_clip.ui.state import request_navigation, clip_state
from auto_clip.ui.video_player import video_player
from auto_clip.ui.workflow import manual_panel
from auto_clip.services.api_budget import settings_for_model


def timecode(seconds):
    minutes, seconds = divmod(float(seconds), 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours:02}:{minutes:02}:{seconds:05.2f}"


@st.cache_data(max_entries=128, show_spinner=False)
def thumbnail(path, version, at, ffmpeg):
    result = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", str(at), "-i", path,
        "-vf", "scale=480:-2", "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
        capture_output=True, timeout=30)
    return result.stdout if result.returncode == 0 else None


def show_thumbnail(pipeline, source, at=0):
    path = Path(source["local_path"])
    try:
        data = thumbnail(str(path), path.stat().st_mtime_ns, min(at, max(0, source["duration"]-0.1)), pipeline.settings.ffmpeg)
        if data:
            st.image(data, width="stretch")
    except (OSError, subprocess.SubprocessError):
        st.caption("Preview unavailable")


def processing_panel():
    if "download_job" in st.session_state or "analysis_job" in st.session_state:
        with st.container(border=True):
            st.markdown("**Processing**")
            download_status()
            analysis_status()


def projects(pipeline):
    repo = pipeline.repository
    title, action = st.columns([5, 1])
    title.title("Projects")
    def new_project():
        st.session_state["create_project"] = True
        st.session_state.pop("delete_project", None)
    action.button("New project", type="primary", on_click=new_project)
    st.caption("Your footage, clips and finished exports.")
    if notice := st.session_state.pop("project_notice", None):
        st.success(notice)
    if not st.session_state.get("create_project"):
        if notice := st.session_state.pop("import_notice", None):
            st.success(notice)
    if st.session_state.get("create_project"):
        with st.container(border=True):
            st.markdown("**Create project**")
            name = st.text_input("Project name (optional)", max_chars=120, key="new-project-name")
            st.caption("Import a video to create the project here. Reimporting the same footage reopens its existing project and clips.")
            import_panel(pipeline.settings, repo, return_workspace="Projects", project_name=name)
            if st.button("Cancel new project", disabled="download_job" in st.session_state):
                st.session_state["create_project"] = False
                st.rerun()
    view = st.radio("Project view", ["Active projects", "Project Trash"], horizontal=True, key="projects-view")
    if source_id := st.session_state.get("delete_project"):
        source = repo.source(source_id)
        with st.container(border=True):
            st.markdown("**Delete project: " + (source["project_name"] or source["title"]) + "?**")
            st.caption("Moves this project and its clips to Project Trash. Original footage, exports and API spending history are retained. You can restore it later.")
            job = st.session_state.get("analysis_job")
            download = st.session_state.get("download_job")
            busy = bool((job and job.source_id == source_id and not job.future.done())
                        or (download and not download.future.done()))
            a, b = st.columns(2)
            if a.button("Move project to Trash", type="primary", disabled=busy):
                try:
                    repo.trash_project(source_id)
                    st.session_state.pop("delete_project", None)
                    if st.session_state.get("context_source") == source_id:
                        st.session_state.pop("context_source", None)
                        st.session_state.pop("active_clip", None)
                    st.session_state["project_notice"] = "Project moved to Trash."
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if b.button("Cancel deletion"):
                st.session_state.pop("delete_project", None)
                st.rerun()
    sources = [source for source in repo.sources(include_deleted=True) if bool(source["project_deleted"]) == (view == "Project Trash")]
    if not sources:
        st.info("Project Trash is empty." if view == "Project Trash" else "No projects yet. Click New project to import your first video.")
        return
    columns = st.columns(3)
    for i, source in enumerate(sources):
        clips = [clip for clip in repo.clips(source["id"], include_deleted=True) if not clip["deleted"]]
        rendered = [c for c in clips if c["render_status"] == "rendered"]
        approved = sum(repo.publishing_approved(c["id"]) for c in clips)
        with columns[i % 3], st.container(border=True):
            show_thumbnail(pipeline, source)
            st.markdown("**" + (source["project_name"] or source["title"]) + "**")
            st.caption(f"{timecode(source['duration'])} / {len(clips)} clips / {len(rendered)} rendered / {approved} approved")
            st.progress(len(rendered)/len(clips) if clips else 0)
            if view == "Project Trash":
                if st.button("Restore project", key=f"restore-project:{source['id']}"):
                    repo.restore_project(source["id"])
                    st.session_state["project_notice"] = "Project restored."
                    st.rerun()
                continue
            a, b = st.columns(2)
            a.button("Resume project", key=f"resume:{source['id']}", on_click=request_navigation,
                args=("Discover" if clips else "Import", source["id"]))
            b.button("Open exports", key=f"exports:{source['id']}", disabled=not rendered,
                on_click=request_navigation, args=("Review", source["id"], rendered[0]["id"] if rendered else None))
            if st.button("Delete project", key=f"delete-project:{source['id']}"):
                st.session_state["delete_project"] = source["id"]
                st.rerun()


def imports(pipeline, source_id):
    st.title("Import")
    ingest, setup = st.columns([1, 1], gap="large")
    with ingest:
        st.markdown("**Add footage**")
        import_panel(pipeline.settings, pipeline.repository)
    with setup:
        if not source_id:
            st.info("Add a video to set up your first clips.")
            return
        source = pipeline.repository.source(source_id)
        st.markdown("**" + source["title"] + "**")
        st.caption(f"{timecode(source['duration'])} / {source['channel'] or 'Local footage'}")
        method = st.radio("Clipping method", ["Manual clipping", "AI clipping"], horizontal=True, key="clipping_method")
        if method == "AI clipping":
            ai_panel(pipeline, source_id)
        else:
            manual_panel(pipeline, source_id)


def _card_decision(repo, clip_id, decision):
    repo.decide(clip_id, decision)
    st.session_state["workspace_notice"] = "Clip kept." if decision == "selected" else "Clip rejected. You can find it with the Rejected filter."


def discover(pipeline, source_id):
    repo = pipeline.repository
    st.title("Discover")
    if not source_id:
        st.info("Import footage to discover or create clips.")
        return
    source = repo.source(source_id)
    filter_col, order_col, type_col = st.columns(3)
    view = filter_col.selectbox("Show clips", ["Candidates", "All clips", "Selected", "Rejected", "Trash"], key=f"discover-filter:{source_id}")
    order = order_col.selectbox("Sort by", ["AI ranking", "Source time", "Duration"], key="discover-order")
    origin = type_col.selectbox("Clip type", ["All", "AI", "Manual"], key="discover-origin")
    clips = [c for c in repo.clips(source_id, include_deleted=True) if
        (bool(c["deleted"]) if view == "Trash" else not c["deleted"] and
         (view == "All clips" or (view == "Candidates" and c["approval"] == "generated") or
          (view == "Selected" and c["approval"] == "selected") or (view == "Rejected" and c["approval"] == "rejected")))
        and (origin == "All" or c["origin"] == origin.lower())]
    clips.sort(key=lambda c: (-c["score"], c["start"]) if order == "AI ranking" else
               (c["start"],) if order == "Source time" else (c["end"]-c["start"],))
    st.caption(f"{len(clips)} clips / {source['title']}")
    if notice := st.session_state.pop("workspace_notice", None):
        st.success(notice)
    if not clips:
        st.info("No clips in this view. Choose another filter or create clips in Import.")
        return
    selected = [c for c in clips if st.session_state.get(f"select:discover:{c['id']}")]
    keep, reject, edit = st.columns(3)
    if keep.button(f"Keep selected ({len(selected)})", disabled=not selected or view == "Trash"):
        for c in selected:
            repo.decide(c["id"], "selected")
        st.rerun()
    if reject.button("Reject selected", disabled=not selected or view == "Trash"):
        for c in selected:
            repo.decide(c["id"], "rejected")
        st.rerun()
    edit.button("Edit first selected", disabled=not selected or view == "Trash", on_click=request_navigation,
        args=("Editor", source_id, selected[0]["id"] if selected else None))
    pages = max(1, (len(clips)+5)//6)
    page = st.number_input("Page", 1, pages, 1, key=f"discover-page:{source_id}:{view}:{origin}") if pages > 1 else 1
    columns = st.columns(3)
    for i, clip in enumerate(clips[(page-1)*6:page*6]):
        payload = json.loads(clip["payload"])
        with columns[i % 3], st.container(border=True):
            show_thumbnail(pipeline, source, clip["start"]+0.1)
            st.checkbox(payload["title"], key=f"select:discover:{clip['id']}")
            rank = f"AI {clip['score']}/100" if clip["origin"] != "manual" else "Manual"
            st.caption(f"{clip['end']-clip['start']:.1f}s / {timecode(clip['start'])} / {rank}")
            st.caption(payload["reason"][:180])
            a, b, c = st.columns(3)
            if view == "Trash":
                if a.button("Restore", key=f"restore:{clip['id']}"):
                    repo.restore_clip(clip["id"])
                    st.rerun()
            else:
                a.button("Keep", key=f"keep:{clip['id']}", on_click=_card_decision, args=(repo, clip["id"], "selected"))
                b.button("Reject", key=f"reject:{clip['id']}", on_click=_card_decision, args=(repo, clip["id"], "rejected"))
                c.button("Edit", key=f"edit-card:{clip['id']}", on_click=request_navigation, args=("Editor", source_id, clip["id"]))
            with st.expander("Preview & details"):
                if st.button("Load lightweight playback", key=f"play-card:{clip['id']}"):
                    st.session_state["discover_playback"] = clip["id"]
                if st.session_state.get("discover_playback") == clip["id"]:
                    from auto_clip.ui.workflow import play_clip
                    play_clip(source["local_path"], clip)
                st.write(payload["reason"])
                for warning in payload.get("warnings", []):
                    st.caption(warning)
                if payload.get("scores"):
                    st.json(payload["scores"])
                if clip["origin"] == "legacy":
                    st.caption("Legacy selection: the original analysis policy is unknown. Existing edits and media are preserved.")
                label = st.selectbox("Clip feedback", list(get_args(FeedbackLabel)), key=f"feedback-label:{clip['id']}")
                note = st.text_area("Feedback notes (optional)", max_chars=1000, key=f"feedback-note:{clip['id']}")
                if st.button("Save clip feedback", key=f"feedback-save:{clip['id']}"):
                    repo.add_feedback(clip["id"], label, note, modes=st.session_state.get("ai_selected_modes", ["funny_moments", "streamer_reactions"]))
                    st.success("Feedback saved locally.")
    evaluation_panel(pipeline, source_id)


def metadata_form(repo, clip, prefix):
    payload = json.loads(clip["payload"])
    with st.form(f"metadata-form:{prefix}:{clip['id']}"):
        title = st.text_input("Title", payload["title"], max_chars=100)
        description = st.text_area("Description", payload["description"])
        tags = st.text_input("Hashtags", " ".join(payload["hashtags"]))
        if st.form_submit_button("Save metadata"):
            try:
                repo.save_clip_edits(clip["id"], repo.editor_settings(clip["id"]), start=clip["start"], end=clip["end"],
                    title=title, description=description, hashtags=tags.split())
                st.session_state.pop(f"edit-draft:{clip['id']}", None)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def review(pipeline, source_id):
    repo = pipeline.repository
    st.title("Review")
    if result := st.session_state.pop("batch-render-result", None):
        st.caption(f"Batch complete / {result['rendered']} rendered / {result['failed']} failed")
        if result["failed"]:
            st.warning("Some clips could not render. Check their captions, watermark and source in the Editor. Completed results are retained.")
    clips = [c for c in repo.clips(source_id) if c["approval"] == "selected"] if source_id else []
    if not clips:
        st.info("Keep clips in Discover or the Editor to build your review queue.")
        return
    view = st.selectbox("Queue status", ["All selected", "Needs render", "Rendered", "Approved"], key="review-status")
    clips = [c for c in clips if view == "All selected" or
             (view == "Needs render" and c["render_status"] != "rendered") or
             (view == "Rendered" and c["render_status"] == "rendered" and not repo.publishing_approved(c["id"])) or
             (view == "Approved" and repo.publishing_approved(c["id"]))]
    if not clips:
        st.caption("No clips in this status.")
        return
    ids = [c["id"] for c in clips]
    selected = st.multiselect("Batch clips", ids, format_func=lambda value: json.loads(repo.clip(value)["payload"])["title"], key=f"batch-review:{source_id}")
    if st.button("Render selected clips", disabled=not selected, key="render-review-batch"):
        progress = st.empty()
        completed, failed = 0, 0
        for clip_id in selected:
            try:
                pipeline.render_clip(clip_id, cpu=repo.preference("use_cpu", False), progress=progress.write)
                completed += 1
            except (ValueError, OSError):
                failed += 1
        st.session_state["batch-render-result"] = {"rendered": completed, "failed": failed}
        st.rerun()
    left, right = st.columns([1, 2], gap="large")
    with left:
        initial = st.session_state.get("active_clip")
        chosen = st.selectbox("Review clip", ids, index=ids.index(initial) if initial in ids else 0,
            format_func=lambda value: json.loads(repo.clip(value)["payload"])["title"], key=f"review-clip:{source_id}:{view}")
        clip = repo.clip(chosen)
        st.caption(clip_state(repo, clip))
        st.button("Return to editor", on_click=request_navigation, args=("Editor", source_id, chosen))
        if st.button("Approve for publishing", disabled=clip["render_status"] != "rendered" or repo.publishing_approved(chosen), type="primary"):
            try:
                repo.approve_publishing(chosen)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        metadata_form(repo, clip, "review")
    with right:
        if clip["render_status"] == "rendered" and clip["output_path"] and Path(clip["output_path"]).is_file():
            video_player(clip["output_path"], key=f"review-playback-{chosen}")
            with Path(clip["output_path"]).open("rb") as handle:
                st.download_button("Download MP4", handle, file_name=f"Auto_Clip-{chosen[:8]}.mp4", mime="video/mp4")
        else:
            show_thumbnail(pipeline, repo.source(source_id), clip["start"])
            st.caption("Not rendered yet. Render from the Editor or select this clip above.")


def publish(pipeline, source_id):
    from auto_clip.ui.compilation import compilation_panel
    repo = pipeline.repository
    st.title("Publish")
    compilation_panel(pipeline, source_id)
    st.divider()
    st.caption("YouTube publishing is not implemented. No authentication or uploads are performed.")
    approved = [c for c in repo.clips(source_id) if repo.publishing_approved(c["id"])] if source_id else []
    st.markdown(f"**Approved queue / {len(approved)} clips**")
    for clip in approved:
        st.write(json.loads(clip["payload"])["title"])
        st.caption("Ready locally / not uploaded")
    a, b = st.columns(2)
    a.text_input("Destination channel", "Not connected", disabled=True)
    b.selectbox("Privacy", ["Private", "Unlisted", "Public"], disabled=True)
    st.text_input("Publishing schedule", "Unavailable until YouTube integration is implemented", disabled=True)
    st.caption("Upload status: unavailable. Upload history: no uploads performed by this version.")
    with repo.connect() as db:
        history = [dict(row) for row in db.execute("SELECT created_at AS time,clip_id,status,privacy,youtube_url FROM uploads ORDER BY id DESC LIMIT 100")]
    if history:
        st.dataframe(history, hide_index=True)


def settings_workspace(pipeline):
    repo, settings = pipeline.repository, pipeline.settings
    st.title("Settings")
    section = st.radio("Settings section", ["General", "AI and transcription", "API usage and spending", "Rendering", "Branding", "Creator presets", "YouTube integration"], horizontal=True)
    busy = "analysis_job" in st.session_state or "download_job" in st.session_state
    if section == "General":
        st.caption("Auto_Clip / local production workspace. One imported source video is one project. Dark theme and drafts are local.")
        st.text_input("Input videos folder", str(settings.input_dir.resolve()), disabled=True)
        st.text_input("Project data folder", str(settings.data_dir.resolve()), disabled=True)
    elif section == "AI and transcription":
        st.caption(f"OpenAI API key: {'configured' if settings.openai_api_key else 'not configured'}. Edit .env to change credentials; keys are never shown here.")
        model = st.text_input("Default AI model", settings.openai_model)
        whisper = st.selectbox("Transcription model", list(dict.fromkeys([settings.whisper_model, "tiny", "base", "small", "medium", "large-v3"])))
        device = st.selectbox("Transcription device", ["auto", "cpu", "cuda"], index=["auto", "cpu", "cuda"].index(settings.device))
        if st.button("Save AI settings", disabled=busy):
            _save_technical(pipeline, {"openai_model": model.strip(), "whisper_model": whisper, "device": device})
    elif section == "API usage and spending":
        limit = st.number_input("Daily API limit (USD)", min_value=0.0, value=float(settings.daily_api_limit_usd), step=0.1, format="%.2f")
        retries = st.number_input("Maximum attempts per request", min_value=1, max_value=3, value=settings.api_retry_attempts)
        if st.button("Save spending limits", disabled=busy):
            _save_technical(pipeline, {"daily_api_limit_usd": str(limit), "api_retry_attempts": retries})
        spending_panel(settings, repo)
        st.caption("Every paid request requires explicit consent. Reservations, daily limits, retry bounds and transcript-analysis caches remain enforced by the processing services.")
    elif section == "Rendering":
        cpu = st.checkbox("Use CPU encoder", value=repo.preference("use_cpu", False))
        if st.button("Save rendering preferences"):
            repo.set_preference("use_cpu", cpu)
            st.success("Rendering preference saved.")
        st.caption(f"{settings.width} × {settings.height} / {settings.fps} fps / H.264 + AAC stereo. NVIDIA NVENC falls back to CPU automatically.")
        with st.expander("FFmpeg configuration"):
            st.code(f"FFmpeg: {settings.ffmpeg}\nFFprobe: {settings.ffprobe}", language=None)
    elif section == "Branding":
        presets = branding_presets(repo)
        chosen = st.selectbox("Global branding preset", list(presets))
        mark = presets[chosen]
        if mark.path and Path(mark.path).is_file():
            st.image(mark.path, width=300)
        enabled = st.checkbox("Apply branding automatically to new clips", value=bool(repo.preference("default_branding", {}).get("path")))
        if st.button("Save default branding"):
            repo.set_preference("default_branding", mark.model_dump() if enabled else Watermark().model_dump())
            st.success("Default saved. Existing clips are unchanged.")
        st.caption("Prime Clips is included. Save additional global branding presets from the Editor's Branding inspector.")
    elif section == "Creator presets":
        creators = repo.preset_creators()
        if creators:
            creator = st.selectbox("Creator", creators)
            for name, framing in repo.presets(creator).items():
                st.write(name)
                st.caption(f"{framing.mode.replace('_', ' ')} / facecam {framing.facecam_ratio:.0%}")
        else:
            st.caption("Save a creator preset in the Editor's Framing inspector.")
    else:
        st.caption("YouTube integration is not implemented. Credentials, authentication, scheduling and uploading will be added separately.")


def _save_technical(pipeline, changes):
    repo = pipeline.repository
    values = {**repo.preference("technical_settings", {}), **changes}
    safe = {key: value for key, value in values.items() if key in PREFERENCE_FIELDS}
    try:
        base = settings_for_model(pipeline.settings, safe.get("openai_model", pipeline.settings.openai_model))
        updated = Settings.model_validate({**base.model_dump(), "openai_api_key": base.openai_api_key, **safe})
        repo.set_preference("technical_settings", safe)
        pipeline.settings = updated
        st.session_state.pop("ai_run_model", None)
        st.success("Settings saved. Future processing uses these values.")
    except ValueError:
        st.error("Choose valid settings and a daily limit of zero or greater. Retry attempts cannot exceed three.")
