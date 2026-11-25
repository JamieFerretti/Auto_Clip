import json
from pathlib import Path

import streamlit as st

from auto_clip.config import Settings
from auto_clip.framing import CropRegion, EditorSettings, Framing, Captions, Watermark
from auto_clip.models import Candidate, Transcript, FeedbackLabel
from typing import get_args
from auto_clip.pipeline import Pipeline
from auto_clip.services.video import preview, source_preview, probe
from auto_clip.ui.crop_canvas import crop_canvas
from auto_clip.ui.import_video import import_panel
from auto_clip.ui.ai_clips import ai_panel
from auto_clip.ui.spending import spending_panel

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
def preview_images(path, source_version, start, end, offset, config, editor_json, transcript_json):
    settings = Settings.model_validate_json(config)
    editor = EditorSettings.model_validate_json(editor_json)
    transcript = Transcript.model_validate_json(transcript_json) if transcript_json else None
    return (source_preview(Path(path), start+offset, settings, editor, draw_boxes=editor.framing.mode == "center"),
            preview(Path(path), start, end, settings, editor, transcript, offset))


def main():
    st.set_page_config(page_title="Auto_Clip · Clip Editor", layout="wide")
    st.title("Auto_Clip · Clip Editor")
    settings = Settings.load()
    # Streamlit reruns should reuse the repository without marking running jobs interrupted.
    if "pipeline" not in st.session_state:
        st.session_state.pipeline = Pipeline(settings)
    pipeline = st.session_state.pipeline
    repo = pipeline.repository
    spending_panel(pipeline.settings, repo)
    import_panel(pipeline.settings, repo)
    ai_panel(pipeline)
    sources = repo.sources()
    with st.sidebar:
        st.header("Clip library")
        if sources:
            with st.expander("Create a manual clip"):
                source_id = st.selectbox("Source video", [s["id"] for s in sources],
                    format_func=lambda value: next(s["title"] for s in sources if s["id"] == value), key="manual_source")
                source = repo.source(source_id)
                start = st.number_input("Start (seconds)", min_value=0.0, value=0.0)
                end = st.number_input("End (seconds)", min_value=0.01, value=min(60.0, source["duration"]))
                if st.button("Create clip"):
                    if not 0 <= start < end <= source["duration"]:
                        st.error("Choose an interval inside the source video.")
                    else:
                        repo.save_candidates(source_id, [Candidate(start=start, end=end, title="Manual clip",
                            description="", hashtags=[], hook="", score=0, reason="Manual selection", excerpt="")])
                        st.rerun()
        clips = repo.clips()
        if not clips:
            st.info("Import a video above, then create a manual clip in the sidebar or run analysis for AI suggestions.")
            return
        clip_id = st.selectbox("Clip", [clip["id"] for clip in clips],
            format_func=lambda value: f"{json.loads(next(c['payload'] for c in clips if c['id']==value))['title']} · {value[:8]}", key="editor_clip")
    clip = repo.clip(clip_id)
    source = repo.source(clip["source_id"])
    draft_key, revision_key = f"draft:{clip_id}", f"revision:{clip_id}"
    editor = st.session_state.get(draft_key, repo.editor_settings(clip_id))
    st.caption(f"{source['title']} · {clip['start']:.2f}–{clip['end']:.2f}s · {clip['approval']}")
    if clip["origin"] == "legacy":
        st.warning("Legacy clip: its original selection settings are unknown. Re-analyze the source to apply the current quality and duration rules; existing files are preserved.")
    payload = json.loads(clip["payload"])
    with st.expander("Selection details and clip feedback"):
        st.write(payload["reason"])
        if payload.get("moment"):
            st.write("Specific moment:", payload["moment"]["description"])
            st.caption("Dialogue attribution: " + payload["moment"]["dialogue_source"] + " · " + payload["moment"]["attribution_reason"])
        if payload.get("scores"):
            st.json(payload["scores"])
        for warning in payload.get("warnings", []):
            st.warning(warning)
        label = st.selectbox("Clip feedback", list(get_args(FeedbackLabel)), key=f"feedback-label:{clip_id}")
        note = st.text_area("Feedback notes (optional)", max_chars=1000, key=f"feedback-note:{clip_id}")
        if st.button("Save clip feedback", key=f"feedback-save:{clip_id}"):
            repo.add_feedback(clip_id, label, note, modes=st.session_state.get("ai_selected_modes", ["funny_moments", "streamer_reactions"]))
            st.success("Feedback saved. Mode/creator feedback counts will guide future analysis; notes are kept locally.")

    with st.expander("Creator crop presets"):
        creator = st.text_input("Creator", value=source["channel"] or "", key=f"creator:{clip_id}")
        presets = repo.presets(creator) if creator else {}
        chosen = st.selectbox("Saved preset", [""] + list(presets), key=f"preset:{clip_id}")
        if st.button("Apply crop preset", disabled=not chosen):
            st.session_state[draft_key] = editor.model_copy(update={"framing": presets[chosen]})
            st.session_state[revision_key] = st.session_state.get(revision_key, 0) + 1
            st.rerun()
        preset_name = st.text_input("Preset name", key=f"preset-name:{clip_id}")
        save_preset = st.button("Save current crop as preset", disabled=not creator.strip() or not preset_name.strip())

    prefix = f"{clip_id}:{st.session_state.get(revision_key, 0)}:"
    mode_label = st.selectbox("Framing mode", list(MODES),
        index=list(MODES.values()).index(editor.framing.mode), key=prefix+"mode")
    framing = editor.framing.model_copy(update={"mode": MODES[mode_label]})
    if framing.mode == "facecam_gameplay":
        percent = st.slider("Facecam height (%)", 10, 90, round(framing.facecam_ratio*100), key=prefix+"ratio")
        framing.facecam_ratio = percent / 100
        st.caption(f"Facecam {percent}% on top · Gameplay {100-percent}% underneath")
        with st.expander("Fine-tune crop with sliders"):
            left, right = st.columns(2)
            with left:
                framing.facecam = region_controls("Facecam (green rectangle)", framing.facecam, prefix+"face:")
            with right:
                framing.gameplay = region_controls("Gameplay (cyan rectangle)", framing.gameplay, prefix+"game:")
    elif framing.mode == "manual":
        with st.expander("Fine-tune crop with sliders"):
            framing.manual = region_controls("Manual crop", framing.manual, prefix+"manual:")
    if st.button("Reset crop"):
        st.session_state[draft_key] = editor.model_copy(update={"framing": Framing(mode=framing.mode)})
        st.session_state[revision_key] = st.session_state.get(revision_key, 0) + 1
        st.rerun()
    st.caption("Positions refer to the original video. Rectangles show the exact aspect-fitted crop after zoom and edge clamping.")
    with st.expander("Captions and watermark — final output placement"):
        transcript_ready = bool(source["transcript_path"] and Path(source["transcript_path"]).is_file())
        st.caption(f"Transcription runs locally using {pipeline.settings.whisper_model}. First use may download model weights. No OpenAI API calls are made.")
        if not transcript_ready:
            st.info("Generate a transcript of the source video to enable caption previews and rendering.")
        if st.button("Transcribe video", key=f"transcribe:{source['id']}", disabled="analysis_job" in st.session_state):
            progress = st.empty()
            try:
                with st.spinner("Transcribing the source video locally… This may take several minutes."):
                    pipeline.transcribe(source["id"], progress=progress.write)
                source = repo.source(source["id"])
                transcript_ready = bool(source["transcript_path"] and Path(source["transcript_path"]).is_file())
                st.success("Transcript saved. Automatic captions are ready.")
            except Exception as exc:
                st.error(str(exc) if isinstance(exc, (ValueError, OSError)) else "Local transcription failed. Check model availability and source audio, then retry.")
        captions = Captions(
            enabled=st.checkbox("Automatic captions", editor.captions.enabled, key=prefix+"captions"),
            x=st.slider("Caption horizontal position", 0.1, 0.9, editor.captions.x, 0.01, key=prefix+"cx"),
            y=st.slider("Caption vertical position", 0.05, 0.95, editor.captions.y, 0.01, key=prefix+"cy"),
            font_size=st.slider("Caption font size", 12, 150, editor.captions.font_size, key=prefix+"font"))
        watermark = Watermark(
            path=st.text_input("Watermark image path (optional)", editor.watermark.path, key=prefix+"mark"),
            x=st.slider("Watermark horizontal position", 0.0, 1.0, editor.watermark.x, 0.01, key=prefix+"wx"),
            y=st.slider("Watermark vertical position", 0.0, 1.0, editor.watermark.y, 0.01, key=prefix+"wy"),
            width=st.slider("Watermark width", 0.02, 0.5, editor.watermark.width, 0.01, key=prefix+"ww"),
            opacity=st.slider("Watermark opacity", 0.0, 1.0, editor.watermark.opacity, 0.01, key=prefix+"wa"))
    editor = EditorSettings(framing=framing, captions=captions, watermark=watermark)
    st.session_state[draft_key] = editor
    if save_preset:
        repo.save_preset(creator, preset_name, framing)
        st.success("Creator crop preset saved.")
    if st.button("Save Changes", type="primary"):
        repo.save_editor_settings(clip_id, editor)
        st.success("Saved. Changed settings invalidate the previous render and upload approval.")

    st.subheader("Visual preview")
    if framing.mode == "center":
        st.caption("Choose Manual crop or Facecam + Gameplay to drag and resize crop boxes on the source frame.")
    offset = st.slider("Preview offset (seconds)", 0.0, max(0.001, clip["end"]-clip["start"]-0.05),
                       0.0, key=f"offset:{clip_id}")
    try:
        transcript_json = Path(source["transcript_path"]).read_text(encoding="utf-8") if captions.enabled and transcript_ready else None
        preview_editor = editor
        if captions.enabled and not transcript_ready:
            st.info("Click Transcribe video under Captions and watermark to generate captions. Showing the framing preview meanwhile.")
            preview_editor = editor.model_copy(update={"captions": captions.model_copy(update={"enabled": False})})
        path = Path(source["local_path"])
        version = [path.stat().st_mtime_ns]
        if watermark.path:
            mark_path = Path(watermark.path).expanduser().resolve(strict=True)
            version.append(mark_path.stat().st_mtime_ns)
        # Keep credentials out of Streamlit's preview cache.
        config = Settings(ffmpeg=settings.ffmpeg, ffprobe=settings.ffprobe,
                          width=settings.width, height=settings.height, fps=settings.fps).model_dump_json()
        with st.spinner("Updating preview…"):
            original, vertical = preview_images(str(path), version, clip["start"], clip["end"], offset,
                config, preview_editor.model_dump_json(), transcript_json)
        left, right = st.columns([2, 1])
        if framing.mode == "center":
            left.image(original, caption="Original video · center crop", use_container_width=True)
        else:
            with left:
                changed = crop_canvas(original, editor, probe(path, settings), settings,
                    context=[clip_id, version, offset, st.session_state.get(revision_key, 0)], key=f"crop-canvas:{clip_id}")
                if changed is not None:
                    st.session_state[draft_key] = editor.model_copy(update={"framing": changed})
                    st.session_state[revision_key] = st.session_state.get(revision_key, 0) + 1
                    st.rerun()
        right.image(vertical, caption="Final composition · captions and watermark included", use_container_width=True)
    except (ValueError, OSError) as exc:
        st.error(str(exc))
    st.video(source["local_path"], start_time=float(clip["start"]))
    approve = st.checkbox("Keep this clip for rendering", clip["approval"] == "selected", key=f"keep:{clip_id}")
    cpu = st.checkbox("Use CPU encoder", key=f"cpu:{clip_id}")
    if st.button("Save and Render Clip", disabled=not approve or (captions.enabled and not transcript_ready)):
        try:
            repo.save_editor_settings(clip_id, editor)
            repo.decide(clip_id, "selected")
            progress = st.empty()
            with st.spinner("Rendering…"):
                output = pipeline.render_clip(clip_id, cpu=cpu, progress=progress.write)
            st.success("Render complete")
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    current_clip = repo.clip(clip_id)
    if current_clip["render_status"] == "rendered" and current_clip["output_path"] and Path(current_clip["output_path"]).is_file():
        st.subheader("Rendered clip")
        st.video(current_clip["output_path"])
