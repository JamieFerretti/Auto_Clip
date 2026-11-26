"""Manual creation and shared setup preferences for the production workspaces."""
import streamlit as st
from auto_clip.models import Candidate
from auto_clip.ui.video_player import video_player
from auto_clip.ui.state import request_navigation

CREATE = "Import"
REVIEW = "Discover"
SETUP_PREFERENCES = {"clipping_method", "ai_count", "ai_allow_short", "ai_min_duration", "ai_max_duration",
    "ai_run_model", "ai_selected_modes", "ai_custom", "ai_quality", "ai_confidence", "ai_context_before",
    "ai_context_after", "ai_audio_cues", "ai_auto_render"}


def queue_navigation(step, source_id=None, clip_id=None):
    request_navigation(step, source_id, clip_id)


def manual_panel(pipeline, source_id):
    repo = pipeline.repository
    source = repo.source(source_id)
    st.subheader("Choose a clip from this footage")
    video_player(source["local_path"], key=f"source-playback-{source_id}")
    start_col, end_col = st.columns(2)
    start = start_col.number_input("Start (seconds)", min_value=0.0, value=0.0, key=f"manual-start:{source_id}")
    end = end_col.number_input("End (seconds)", min_value=0.01, value=min(60.0, source["duration"]), key=f"manual-end:{source_id}")
    if st.button("Create clip", type="primary"):
        if not 0 <= start < end <= source["duration"]:
            st.error("Choose an interval inside the source video.")
        else:
            candidate = Candidate(start=start, end=end, title=f"Manual clip {start:.1f}–{end:.1f}s",
                description="", hashtags=[], hook="", score=0, reason="Manual selection", excerpt="")
            repo.save_candidates(source_id, [candidate])
            clip = next(clip for clip in repo.clips(source_id, include_deleted=True) if clip["start"] == start and clip["end"] == end)
            if clip["deleted"]:
                repo.restore_clip(clip["id"])
            queue_navigation("Editor", source_id, clip["id"])
            st.rerun()
