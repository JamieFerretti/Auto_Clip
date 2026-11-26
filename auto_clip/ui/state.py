"""Workspace navigation and editor drafts, independent of processing services."""
import json

import streamlit as st

WORKSPACES = ["Projects", "Import", "Discover", "Editor", "Review", "Publish", "Settings"]


def saved_draft(repo, clip_id):
    clip = repo.clip(clip_id)
    payload = json.loads(clip["payload"])
    return {"editor": repo.editor_settings(clip_id), "start": clip["start"], "end": clip["end"],
            "title": payload["title"], "description": payload["description"], "hashtags": payload["hashtags"]}


def draft_for(repo, clip_id):
    key = f"edit-draft:{clip_id}"
    if key not in st.session_state:
        st.session_state[key] = saved_draft(repo, clip_id)
    return st.session_state[key]


def dirty(repo, clip_id=None):
    clip_id = clip_id or st.session_state.get("active_clip")
    return bool(clip_id and f"edit-draft:{clip_id}" in st.session_state
                and draft_for(repo, clip_id) != saved_draft(repo, clip_id))


def save_draft(repo, clip_id):
    draft = draft_for(repo, clip_id)
    repo.save_clip_edits(clip_id, **draft)
    st.session_state[f"edit-draft:{clip_id}"] = saved_draft(repo, clip_id)


def request_navigation(workspace, source_id=None, clip_id=None):
    st.session_state["pending_navigation"] = {"workspace": workspace, "source_id": source_id, "clip_id": clip_id}


def apply_navigation(repo):
    pending = st.session_state.get("pending_navigation")
    if not pending:
        return
    if pending["source_id"] and repo.source(pending["source_id"])["project_deleted"]:
        st.session_state["workspace"] = "Projects"
        st.session_state.pop("pending_navigation", None)
        st.session_state.pop("navigation_guard", None)
        st.session_state["project_notice"] = "This project is in Project Trash. Restore it to continue."
        return
    if dirty(repo):
        st.session_state["navigation_guard"] = True
        return
    st.session_state["workspace"] = pending["workspace"]
    if pending["source_id"]:
        st.session_state["context_source"] = pending["source_id"]
    if pending["clip_id"]:
        st.session_state["active_clip"] = pending["clip_id"]
    elif pending["source_id"] and st.session_state.get("active_clip"):
        if repo.clip(st.session_state["active_clip"])["source_id"] != pending["source_id"]:
            st.session_state.pop("active_clip", None)
    st.session_state.pop("pending_navigation", None)
    st.session_state.pop("navigation_guard", None)


def navigation_guard(repo):
    if not st.session_state.get("navigation_guard"):
        return False
    st.warning("You have unsaved clip changes. Save or discard them before leaving this clip.")
    save, discard, stay = st.columns(3)
    if save.button("Save and continue", type="primary"):
        try:
            save_draft(repo, st.session_state["active_clip"])
            apply_navigation(repo)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    if discard.button("Discard and continue"):
        clip_id = st.session_state["active_clip"]
        st.session_state[f"edit-draft:{clip_id}"] = saved_draft(repo, clip_id)
        st.session_state[f"revision:{clip_id}"] = st.session_state.get(f"revision:{clip_id}", 0) + 1
        apply_navigation(repo)
        st.rerun()
    if stay.button("Stay in editor"):
        st.session_state.pop("navigation_guard", None)
        st.session_state.pop("pending_navigation", None)
        st.rerun()
    return True


def preserve_preferences():
    from auto_clip.ui.workflow import SETUP_PREFERENCES
    for key in list(st.session_state):
        if key.endswith(":upload"):
            continue  # UploadedFile widget state is read-only; its image is already in the draft.
        if key in SETUP_PREFERENCES or key.startswith(("manual-start:", "manual-end:", "edit-draft:", "revision:", "edit:", "meta:", "timeline:", "creator:", "preset:", "preview-view:", "brand:", "caption-preset:", "select:", "discover-filter:", "batch-review:")):
            st.session_state[key] = st.session_state[key]


def clip_state(repo, clip):
    if clip["deleted"]:
        return "Trash"
    if repo.publishing_approved(clip["id"]):
        return "Approved"
    if clip["render_status"] == "rendered":
        return "Rendered"
    return "Selected" if clip["approval"] == "selected" else "Rejected" if clip["approval"] == "rejected" else "Candidate"
