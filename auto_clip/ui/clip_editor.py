"""Application shell and contextual production editor."""
import json
import math
import hashlib
from pathlib import Path

import streamlit as st

from auto_clip.config import Settings
from auto_clip.framing import CropRegion, EditorSettings, Framing, Captions, Watermark
from auto_clip.models import Transcript
from auto_clip.pipeline import Pipeline
from auto_clip.services.video import preview, source_preview, probe
from auto_clip.ui.crop_canvas import crop_canvas
from auto_clip.ui.video_player import video_player
from auto_clip.ui.presets import initialize_presets, branding_presets, CAPTION_PRESETS
from auto_clip.ui.state import (WORKSPACES, request_navigation, apply_navigation, navigation_guard,
    preserve_preferences, draft_for, dirty, save_draft, saved_draft, clip_state)
from auto_clip.ui.theme import apply_theme
from auto_clip.ui import workspaces

MODES = {"Center crop": "center", "Manual crop": "manual", "Facecam + Gameplay": "facecam_gameplay"}


def region_controls(label, region, prefix):
    st.markdown(f"**{label}**")
    x = st.slider("Horizontal position", 0.0, 1.0, float(region.x), 0.0001, format="%.3f", key=prefix+"x")
    y = st.slider("Vertical position", 0.0, 1.0, float(region.y), 0.0001, format="%.3f", key=prefix+"y")
    width = st.slider("Crop width", 0.02, 1.0, float(region.width), 0.0001, format="%.3f", key=prefix+"w")
    height = st.slider("Crop height", 0.02, 1.0, float(region.height), 0.0001, format="%.3f", key=prefix+"h")
    zoom = st.slider("Zoom", 1.0, 10.0, float(region.zoom), 0.1, key=prefix+"z")
    return CropRegion(x=x, y=y, width=width, height=height, zoom=zoom)


@st.cache_data(max_entries=24, show_spinner=False)
def preview_image(path, source_version, start, end, offset, config, editor_json, transcript_json, view):
    settings = Settings.model_validate_json(config)
    editor = EditorSettings.model_validate_json(editor_json)
    transcript = Transcript.model_validate_json(transcript_json) if transcript_json else None
    if view == "Crop boxes":
        return source_preview(Path(path), start+offset, settings, editor, draw_boxes=editor.framing.mode == "center")
    return preview(Path(path), start, end, settings, editor, transcript, offset)


def main():
    st.set_page_config(page_title="Auto_Clip", page_icon=":material/movie_edit:", layout="wide")
    apply_theme()
    if "pipeline" not in st.session_state:
        pipeline = Pipeline(Settings.load())
        initialize_presets(pipeline)
        st.session_state.pipeline = pipeline
    pipeline = st.session_state.pipeline
    pipeline.refresh_preferences()
    repo = pipeline.repository
    active = st.session_state.get("active_clip")
    if active and repo.source(repo.clip(active)["source_id"])["project_deleted"]:
        st.session_state.pop("active_clip", None)
    preserve_preferences()
    apply_navigation(repo)
    workspace = st.session_state.setdefault("workspace", "Projects")
    sources = repo.sources()
    ids = [source["id"] for source in sources]
    if st.session_state.get("context_source") not in ids:
        st.session_state["context_source"] = ids[0] if ids else None
    source_id = st.session_state.get("context_source")
    with st.sidebar:
        st.html('<div class="ac-brand">Auto<span>_Clip</span></div><div class="ac-kicker">Production studio</div>')
        st.space("small")
        icons = ["folder", "upload", "auto_awesome", "movie_edit", "fact_check", "send", "settings"]
        for name, icon in zip(WORKSPACES, icons):
            st.button(name, key=f"nav:{name}", type="primary" if workspace == name else "secondary",
                disabled=workspace == name, on_click=request_navigation, args=(name,), width="stretch", icon=f":material/{icon}:")
        st.divider()
        if sources:
            st.session_state["project_selector"] = source_id
            def change_project():
                request_navigation(workspace, st.session_state["project_selector"])
            st.selectbox("Current project", ids, key="project_selector", on_change=change_project,
                format_func=lambda value: next(s["project_name"] or s["title"] for s in sources if s["id"] == value))
            st.caption(f"{len(repo.clips(source_id))} clips in this project")
        else:
            st.caption("No project selected")
    workspaces.processing_panel()
    if navigation_guard(repo):
        return
    if error := st.session_state.get("ai_error"):
        st.error(error)
    if workspace == "Projects":
        workspaces.projects(pipeline)
    elif workspace == "Import":
        workspaces.imports(pipeline, source_id)
    elif workspace == "Discover":
        workspaces.discover(pipeline, source_id)
    elif workspace == "Editor":
        editor_workspace(pipeline, source_id)
    elif workspace == "Review":
        workspaces.review(pipeline, source_id)
    elif workspace == "Publish":
        workspaces.publish(pipeline, source_id)
    else:
        workspaces.settings_workspace(pipeline)


def _bump(clip_id):
    key = f"revision:{clip_id}"
    st.session_state[key] = st.session_state.get(key, 0) + 1


def _view(clip_id, view):
    st.session_state[f"preview-view:{clip_id}"] = view


def editor_workspace(pipeline, source_id):
    repo = pipeline.repository
    st.title("Editor")
    if notice := st.session_state.pop("editor_notice", None):
        st.success(notice)
    clips = sorted(repo.clips(source_id, include_deleted=True), key=lambda c: (c["start"], c["id"])) if source_id else []
    if not clips:
        st.info("Choose a project and create clips in Import, or open a candidate from Discover.")
        return
    library, center, inspector = st.columns([1, 3.5, 1.8], gap="medium")
    with library:
        st.markdown("**Clip library**")
        view = st.selectbox("Library filter", ["Active", "Selected", "Trash"], label_visibility="collapsed")
        visible = [c for c in clips if bool(c["deleted"]) == (view == "Trash") and (view != "Selected" or c["approval"] == "selected")]
        active = st.session_state.get("active_clip")
        if active not in [c["id"] for c in visible]:
            if active and dirty(repo, active):
                st.warning("Save or discard current changes before filtering this clip out.")
                visible = [repo.clip(active)] + visible
            else:
                active = visible[0]["id"] if visible else None
                st.session_state["active_clip"] = active
        with st.container(height=490, border=False):
            for clip in visible:
                payload = json.loads(clip["payload"])
                st.button(payload["title"], key=f"library:{clip['id']}", type="primary" if clip["id"] == active else "secondary",
                    disabled=clip["id"] == active, on_click=request_navigation, args=("Editor", source_id, clip["id"]))
                st.caption(f"{clip['end']-clip['start']:.1f}s / {clip_state(repo, clip)}")
        if active:
            ids = [c["id"] for c in visible]
            index = ids.index(active)
            a, b = st.columns(2)
            a.button("Prev", disabled=index == 0, on_click=request_navigation, args=("Editor", source_id, ids[max(0,index-1)]))
            b.button("Next", disabled=index == len(ids)-1, on_click=request_navigation, args=("Editor", source_id, ids[min(len(ids)-1,index+1)]))
            if not repo.clip(active)["deleted"]:
                if st.button("Keep clip", disabled=repo.clip(active)["approval"] == "selected"):
                    repo.decide(active, "selected")
                    st.rerun()
                if st.button("Delete clip"):
                    if dirty(repo, active):
                        st.warning("Save changes before moving this clip to Trash.")
                    else:
                        repo.trash_clip(active)
                        st.session_state.pop("active_clip", None)
                        st.session_state["editor_notice"] = "Clip moved to Trash."
                        st.rerun()
    if not active:
        center.caption("No clips in this library view.")
        return
    clip = repo.clip(active)
    source = repo.source(clip["source_id"])
    if clip["deleted"]:
        with center:
            st.caption("This clip is in recoverable Trash. Crops and rendered files are retained.")
            if st.button("Restore clip"):
                repo.restore_clip(active)
                st.session_state["editor_notice"] = "Clip restored."
                st.rerun()
        return
    draft = draft_for(repo, active)
    if st.session_state.pop(f"next-render-view:{active}", False):
        _view(active, "Rendered clip")
    if name := st.session_state.pop(f"next-preset:{active}", None):
        st.session_state[f"preset:{active}"] = name
    with inspector, st.container(key="editor-inspector", height=650, border=False):
        tab = st.radio("Inspector", ["Framing", "Captions", "Branding", "Metadata"], horizontal=True, key="inspector-tab")
        editor = draft["editor"].model_copy(deep=True)
        prefix = f"edit:{active}:{st.session_state.get(f'revision:{active}', 0)}:"
        if tab == "Framing":
            editor.framing = framing_inspector(pipeline, clip, source, editor.framing, prefix)
        elif tab == "Captions":
            editor.captions = captions_inspector(pipeline, source, editor.captions, prefix)
        elif tab == "Branding":
            editor.watermark = branding_inspector(pipeline, editor.watermark, prefix)
        else:
            draft["title"] = st.text_input("Title", draft["title"], max_chars=100, key=prefix+"title")
            draft["description"] = st.text_area("Description", draft["description"], max_chars=5000, key=prefix+"description")
            draft["hashtags"] = st.text_input("Hashtags", " ".join(draft["hashtags"]), key=prefix+"hashtags").split()
        draft["editor"] = editor
    with center:
        st.markdown("**" + draft["title"] + "**")
        st.caption(f"{clip_state(repo, clip)} / {source['title']}" + (" / Unsaved changes" if dirty(repo, active) else " / Saved"))
        show_editor_preview(pipeline, clip, source, draft)
    timeline(pipeline, clip, source, draft)
    editor_actions(pipeline, clip, draft)


def framing_inspector(pipeline, clip, source, framing, prefix):
    repo = pipeline.repository
    label = st.selectbox("Framing mode", list(MODES), index=list(MODES.values()).index(framing.mode), key=prefix+"mode")
    framing.mode = MODES[label]
    if framing.mode == "facecam_gameplay":
        framing.facecam_ratio = st.slider("Facecam height (%)", 10, 90, round(framing.facecam_ratio*100), key=prefix+"ratio")/100
        with st.expander("Fine-tune crop with sliders"):
            framing.facecam = region_controls("Facecam", framing.facecam, prefix+"face:")
            framing.gameplay = region_controls("Gameplay", framing.gameplay, prefix+"game:")
    elif framing.mode == "manual":
        with st.expander("Fine-tune crop with sliders"):
            framing.manual = region_controls("Manual crop", framing.manual, prefix+"manual:")
    if st.button("Reset crop"):
        draft = draft_for(repo, clip["id"])
        draft["editor"] = draft["editor"].model_copy(update={"framing": Framing(mode=framing.mode)}, deep=True)
        _bump(clip["id"])
        st.rerun()
    with st.expander("Creator crop presets"):
        creator_key = f"creator:{clip['id']}"
        creators = repo.preset_creators()
        if creators:
            def select_creator():
                chosen = st.session_state[f"browse-creator:{clip['id']}"]
                if chosen:
                    st.session_state[creator_key] = chosen
                    st.session_state[f"preset:{clip['id']}"] = ""
            st.selectbox("Browse saved creators", [""]+creators, key=f"browse-creator:{clip['id']}", on_change=select_creator)
        creator = st.text_input("Creator", source["channel"] or "", key=creator_key, max_chars=200)
        presets = repo.presets(creator)
        chosen = st.selectbox("Saved preset", [""]+list(presets), key=f"preset:{clip['id']}")
        if st.button("Apply crop preset", disabled=not chosen):
            draft_for(repo, clip["id"])["editor"].framing = presets[chosen].model_copy(deep=True)
            repo.set_source_creator(source["id"], creator)
            _bump(clip["id"])
            st.rerun()
        name = st.text_input("Preset name", max_chars=200, key=prefix+"preset-name")
        if st.button("Save current crop as preset", disabled=not creator.strip() or not name.strip()):
            repo.save_preset(creator, name, framing)
            repo.set_source_creator(source["id"], creator)
            draft_for(repo, clip["id"])["editor"].framing = framing.model_copy(deep=True)
            st.session_state[f"next-preset:{clip['id']}"] = name.strip()
            st.session_state["editor_notice"] = "Creator crop preset saved."
            st.rerun()
    return framing


def captions_inspector(pipeline, source, captions, prefix):
    ready = bool(source["transcript_path"] and Path(source["transcript_path"]).is_file())
    if not ready:
        st.caption("A local transcript is needed for automatic captions.")
    if st.button("Transcribe video", disabled="analysis_job" in st.session_state):
        try:
            progress = st.empty()
            with st.spinner("Transcribing locally..."):
                pipeline.transcribe(source["id"], progress=progress.write)
            st.rerun()
        except (ValueError, OSError) as exc:
            st.error(str(exc))
        except Exception:
            st.error("Local transcription failed. Check model availability and source audio.")
    captions.enabled = st.checkbox("Automatic captions", captions.enabled, key=prefix+"captions")
    preset = st.selectbox("Caption preset", [""]+list(CAPTION_PRESETS), key=prefix+"caption-preset")
    if st.button("Apply caption preset", disabled=not preset):
        active = st.session_state["active_clip"]
        draft_for(pipeline.repository, active)["editor"].captions = CAPTION_PRESETS[preset].model_copy(deep=True)
        _bump(active)
        st.rerun()
    captions.font_size = st.slider("Caption font size", 12, 150, captions.font_size, key=prefix+"font")
    with st.expander("Caption placement"):
        captions.x = st.slider("Caption horizontal position", 0.1, 0.9, captions.x, 0.01, key=prefix+"cx")
        captions.y = st.slider("Caption vertical position", 0.05, 0.95, captions.y, 0.01, key=prefix+"cy")
    st.caption("Bold white text with a dark outline. Transcript text correction is not supported yet.")
    return captions


def branding_inspector(pipeline, mark, prefix):
    from PIL import Image
    presets = branding_presets(pipeline.repository)
    selected = st.selectbox("Branding preset", [""]+list(presets), key=prefix+"branding")
    if st.button("Apply branding preset", disabled=not selected):
        active = st.session_state["active_clip"]
        draft_for(pipeline.repository, active)["editor"].watermark = presets[selected].model_copy(deep=True)
        _bump(active)
        st.rerun()
    upload = st.file_uploader("Watermark image", type=["png", "jpg", "jpeg"], key=prefix+"upload")
    if upload:
        data = upload.getvalue()
        target = pipeline.settings.data_dir / "branding" / (hashlib.sha256(data).hexdigest()+".png")
        try:
            if not target.exists():
                from io import BytesIO
                with Image.open(BytesIO(data)) as image:
                    image.convert("RGBA").save(target)
            mark.path = str(target)
        except (OSError, ValueError):
            st.error("Choose a valid PNG or JPEG watermark.")
    with st.expander("Watermark placement"):
        mark.x = st.slider("Watermark horizontal position", 0.0, 1.0, mark.x, 0.01, key=prefix+"wx")
        mark.y = st.slider("Watermark vertical position", 0.0, 1.0, mark.y, 0.01, key=prefix+"wy")
        mark.width = st.slider("Watermark width", 0.02, 0.5, mark.width, 0.01, key=prefix+"ww")
        mark.opacity = st.slider("Watermark opacity", 0.0, 1.0, mark.opacity, 0.01, key=prefix+"wa")
        mark.path = st.text_input("Watermark image path (optional)", mark.path, key=prefix+"mark")
    if st.button("Remove watermark"):
        active = st.session_state["active_clip"]
        draft_for(pipeline.repository, active)["editor"].watermark = Watermark()
        _bump(active)
        st.rerun()
    with st.expander("Save global branding preset"):
        name = st.text_input("Branding preset name", max_chars=80, key=prefix+"brand-name")
        if st.button("Save branding preset", disabled=not name.strip()):
            values = pipeline.repository.preference("branding_presets", {})
            values[name.strip()] = mark.model_dump()
            pipeline.repository.set_preference("branding_presets", values)
            st.success("Branding preset saved.")
    return mark


def show_editor_preview(pipeline, clip, source, draft):
    clip_id = clip["id"]
    view = st.radio("Preview", ["Crop & composition", "Source playback", "Rendered clip"], horizontal=True, key=f"preview-view:{clip_id}")
    if view == "Rendered clip":
        if dirty(pipeline.repository, clip_id):
            st.info("Save and render these changes to preview the current version.")
        elif clip["render_status"] == "rendered" and clip["output_path"] and Path(clip["output_path"]).is_file():
            video_player(clip["output_path"], key=f"rendered-playback-{clip_id}")
            with Path(clip["output_path"]).open("rb") as handle:
                st.download_button("Download MP4", handle, file_name=f"Auto_Clip-{clip_id[:8]}.mp4", mime="video/mp4")
        else:
            st.caption("Render a preview to see this clip with audio.")
        return
    start, end = draft["start"], draft["end"]
    if not 0 <= start < end <= source["duration"]:
        st.warning("Choose valid trim points on the timeline.")
        return
    if view == "Source playback":
        video_player(source["local_path"], key=f"source-clip-{clip_id}", start_time=math.floor(start), end_time=math.ceil(end))
        st.caption("Source playback / crop composition appears in Rendered clip. Player bounds round outward to whole seconds.")
        return
    editor = draft["editor"]
    path = Path(source["local_path"])
    try:
        info = probe(path, pipeline.settings)
        if not info["audio"]:
            st.warning("This source has no audio track. Import the merged MP4 with audio.")
        position_key = f"position:{clip_id}:{start}:{end}"
        position = st.slider("Preview position", float(start), float(max(start+0.001, end-0.05)), float(start), step=0.01, key=position_key)
        transcript_json = Path(source["transcript_path"]).read_text(encoding="utf-8") if editor.captions.enabled and source["transcript_path"] else None
        if editor.captions.enabled and not transcript_json:
            st.caption("Framing preview only. Generate a transcript in Captions to include captions.")
            editor = editor.model_copy(update={"captions": editor.captions.model_copy(update={"enabled": False})})
        settings = pipeline.settings
        config = Settings(ffmpeg=settings.ffmpeg, ffprobe=settings.ffprobe, width=settings.width, height=settings.height, fps=settings.fps).model_dump_json()
        version = [path.stat().st_mtime_ns]
        if editor.watermark.path:
            version.append(Path(editor.watermark.path).expanduser().resolve(strict=True).stat().st_mtime_ns)
        original = preview_image(str(path), version, start, end, position-start, config, editor.model_dump_json(), transcript_json, "Crop boxes")
        composed = preview_image(str(path), version, start, end, position-start, config, editor.model_dump_json(), transcript_json, "Composition")
        canvas, vertical = st.columns([2.1, 1])
        with canvas:
            if editor.framing.mode == "center":
                st.image(original, width="stretch")
            else:
                changed = crop_canvas(original, editor, info, settings,
                    context=[clip_id, version, position, st.session_state.get(f"revision:{clip_id}", 0)], key=f"crop-canvas:{clip_id}")
                if changed is not None:
                    draft["editor"] = draft["editor"].model_copy(update={"framing": changed}, deep=True)
                    _bump(clip_id)
                    st.rerun()
            st.caption("Source / drag crop boxes")
        vertical.image(composed, width="stretch")
        vertical.caption("1080 × 1920 composition")
        st.caption("Still-frame preview. Choose Source playback or Rendered clip for sound.")
    except (ValueError, OSError) as exc:
        st.error(str(exc))


def timeline(pipeline, clip, source, draft):
    clip_id = clip["id"]
    rev = st.session_state.get(f"revision:{clip_id}", 0)
    prefix = f"timeline:{clip_id}:{rev}:"
    with st.container(border=True):
        a, b = st.columns([4, 1])
        a.caption(f"{workspaces.timecode(draft['start'])} → {workspaces.timecode(draft['end'])} / {draft['end']-draft['start']:.2f}s selected")
        b.button("Play selected range", on_click=_view, args=(clip_id, "Source playback"))
        valid = 0 <= draft["start"] < draft["end"] <= source["duration"]
        points = (float(draft["start"]), float(draft["end"])) if valid else (float(clip["start"]), float(clip["end"]))
        def change_range():
            draft["start"], draft["end"] = st.session_state[prefix+"range"]
            _bump(clip_id)
        st.slider("Trim range (seconds)", 0.0, float(source["duration"]), points, step=0.01, key=prefix+"range", on_change=change_range)
        with st.expander("Precise trim points"):
            a, b = st.columns(2)
            def change_numbers():
                draft["start"] = st.session_state[prefix+"start"]
                draft["end"] = st.session_state[prefix+"end"]
                _bump(clip_id)
            a.number_input("Start (seconds)", min_value=0.0, max_value=float(source["duration"]), value=float(draft["start"]), step=0.01,
                key=prefix+"start", on_change=change_numbers)
            b.number_input("End (seconds)", min_value=0.0, max_value=float(source["duration"]), value=float(draft["end"]), step=0.01,
                key=prefix+"end", on_change=change_numbers)


def editor_actions(pipeline, clip, draft):
    repo, clip_id = pipeline.repository, clip["id"]
    with st.container(key="editor-actions"):
        status, save, render, approve = st.columns([2, 1, 1, 1])
        status.caption("Unsaved changes" if dirty(repo, clip_id) else "All changes saved")
        if save.button("Save Changes", type="primary"):
            try:
                save_draft(repo, clip_id)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if render.button("Render Preview"):
            try:
                save_draft(repo, clip_id)
                if repo.clip(clip_id)["approval"] != "selected":
                    repo.decide(clip_id, "selected")
                progress = st.empty()
                with st.spinner("Rendering preview..."):
                    pipeline.render_clip(clip_id, cpu=repo.preference("use_cpu", False), progress=progress.write)
                st.session_state[f"next-render-view:{clip_id}"] = True
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
        current = repo.clip(clip_id)
        if approve.button("Approve Clip", disabled=dirty(repo, clip_id) or current["render_status"] != "rendered" or repo.publishing_approved(clip_id)):
            try:
                repo.approve_publishing(clip_id)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
