"""Native video playback with a direct user gesture to enable sound."""
from pathlib import Path

import streamlit as st


_sound_control = st.components.v2.component(
    "auto_clip.video_sound",
    html='<button type="button">Play with sound</button><p role="status" aria-live="polite"></p>',
    css='''button { padding:6px 12px; border:1px solid #888; border-radius:6px;
        background:var(--st-background-color); color:var(--st-text-color); cursor:pointer; }
        p { margin:6px 0; font:13px var(--st-font); color:var(--st-text-color); }''',
    js=Path(__file__).with_suffix(".js").read_text(encoding="utf-8"),
)


def video_player(path, *, key, **kwargs):
    # A distinct container prevents one clip inheriting another player's DOM
    # state. The button can additionally reset volume through a real user gesture.
    with st.container(key=key):
        st.video(str(path), muted=False, width=640, **kwargs)
        _sound_control(data={"container_key": key}, key=f"sound:{key}")
