"""Project-scoped assembly order and local MP4 export."""
import json
from pathlib import Path
import random

import streamlit as st

from auto_clip.ui.video_player import video_player


def reconcile_order(saved, available):
    order = []
    for clip_id in saved + available:
        if clip_id in available and clip_id not in order:
            order.append(clip_id)
    return order


def _sequence(repo, source_id, available):
    saved = repo.preference(f"compilation:{source_id}", {})
    return {"order": reconcile_order(saved.get("order", []), available),
            "excluded": [clip_id for clip_id in saved.get("excluded", []) if clip_id in available]}


def _move(repo, source_id, available, clip_id, delta):
    sequence = _sequence(repo, source_id, available)
    index = sequence["order"].index(clip_id)
    target = index + delta
    if 0 <= target < len(sequence["order"]):
        sequence["order"][index], sequence["order"][target] = sequence["order"][target], sequence["order"][index]
    repo.set_preference(f"compilation:{source_id}", sequence)


def _shuffle(repo, source_id, available):
    sequence = _sequence(repo, source_id, available)
    previous = [clip_id for clip_id in sequence["order"] if clip_id not in sequence["excluded"]]
    shuffled = previous[:]
    random.SystemRandom().shuffle(shuffled)
    if len(previous) > 1 and shuffled == previous:
        shuffled = previous[1:] + previous[:1]
    pending = iter(shuffled)
    sequence["order"] = [next(pending) if clip_id in previous else clip_id for clip_id in sequence["order"]]
    repo.set_preference(f"compilation:{source_id}", sequence)


def _reset(repo, source_id, available):
    sequence = _sequence(repo, source_id, available)
    sequence["order"] = available
    repo.set_preference(f"compilation:{source_id}", sequence)


def _include(repo, source_id, available, clip_id, widget_key):
    sequence = _sequence(repo, source_id, available)
    sequence["excluded"] = [value for value in sequence["excluded"] if value != clip_id]
    if not st.session_state[widget_key]:
        sequence["excluded"].append(clip_id)
    repo.set_preference(f"compilation:{source_id}", sequence)


def compilation_panel(pipeline, source_id):
    repo = pipeline.repository
    st.markdown("**Combine clips into one MP4**")
    st.caption("Choose the order, then build one video with clips back to back. Each clip keeps its rendered crop, captions, watermark and audio. No upload or AI request is made.")
    clips = sorted([clip for clip in repo.clips(source_id) if clip["approval"] == "selected"
        and clip["render_status"] == "rendered" and clip["output_path"] and Path(clip["output_path"]).is_file()],
        key=lambda clip: (clip["start"], clip["id"])) if source_id else []
    if not clips:
        st.info("Keep and render clips in Editor or Review first. Rendered clips from the current project will appear here.")
        return
    available = [clip["id"] for clip in clips]
    by_id = {clip["id"]: clip for clip in clips}
    sequence = _sequence(repo, source_id, available)
    included = [clip_id for clip_id in sequence["order"] if clip_id not in sequence["excluded"]]
    order_panel, export_panel = st.columns([2, 1], gap="large")
    with order_panel:
        st.markdown("**Final video order**")
        shuffle, reset = st.columns(2)
        shuffle.button("Random order", disabled=len(included) < 2, on_click=_shuffle, args=(repo, source_id, available))
        reset.button("Reset to source order", on_click=_reset, args=(repo, source_id, available))
        for index, clip_id in enumerate(sequence["order"]):
            clip = by_id[clip_id]
            title = json.loads(clip["payload"])["title"]
            with st.container(border=True):
                label, up, down = st.columns([6, 1, 1])
                checkbox_key = f"compilation-include:{source_id}:{clip_id}"
                label.checkbox(title, value=clip_id in included, key=checkbox_key, on_change=_include,
                    args=(repo, source_id, available, clip_id, checkbox_key))
                position = str(included.index(clip_id)+1) if clip_id in included else "Excluded"
                label.caption(f"{position} / {clip['end']-clip['start']:.2f}s / source {clip['start']:.2f}s")
                up.button("↑", help="Move clip up", disabled=index == 0, key=f"compilation-up:{clip_id}",
                    on_click=_move, args=(repo, source_id, available, clip_id, -1))
                down.button("↓", help="Move clip down", disabled=index == len(available)-1, key=f"compilation-down:{clip_id}",
                    on_click=_move, args=(repo, source_id, available, clip_id, 1))
    with export_panel:
        length = sum(by_id[clip_id]["end"]-by_id[clip_id]["start"] for clip_id in included)
        st.markdown("**Combined export**")
        st.caption(f"{len(included)} clips / about {length:.1f}s / {pipeline.settings.width} × {pipeline.settings.height}")
        st.caption("Uncheck a clip to leave it out. Random order shuffles once per click; the displayed order is saved for this project.")
        if st.button("Build combined MP4", type="primary", disabled=not included):
            try:
                progress = st.empty()
                with st.spinner("Combining clips..."):
                    pipeline.combine_clips(source_id, included, cpu=repo.preference("use_cpu", False), progress=progress.write)
                st.success("Combined MP4 ready.")
            except (ValueError, OSError) as exc:
                st.error(str(exc))
        if included:
            try:
                output, _ = pipeline.compilation_plan(source_id, included)
                if output.is_file():
                    with output.open("rb") as handle:
                        st.download_button("Download combined MP4", handle, file_name=f"Auto_Clip-combined-{source_id[:8]}.mp4", mime="video/mp4")
                    if st.checkbox("Preview combined MP4", key=f"compilation-preview:{source_id}"):
                        video_player(output, key=f"compilation-playback-{source_id}")
                else:
                    st.caption("Build the combined video after changing the order or selected clips.")
            except (ValueError, OSError) as exc:
                st.error(str(exc))
