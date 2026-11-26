"""YouTube downloads run in a local thread; only the UI thread calls Streamlit."""
from concurrent.futures import Future
import json
import os
from pathlib import Path
from threading import Lock, Thread

import streamlit as st

from auto_clip.services.ingestion import IngestionService, EXTENSIONS
from auto_clip.services.youtube_download import YouTubeDownloadService


class DownloadJob:
    def __init__(self, service, url, authorized):
        self.future = Future()
        self.lock = Lock()
        self.message, self.percent = "Starting download…", None

        def progress(message, percent=None):
            with self.lock:
                self.message, self.percent = message, percent

        def run():
            try:
                self.future.set_result(service.download(url, authorized, progress))
            except Exception as exc:
                self.future.set_exception(exc)

        Thread(target=run, name="auto-clip-download", daemon=True).start()

    def status(self):
        with self.lock:
            return self.message, self.percent


@st.fragment(run_every="1s")
def download_status():
    job = st.session_state.get("download_job")
    if job is None:
        return
    message, percent = job.status()
    st.info(message)
    if percent is not None:
        st.progress(percent)
    if job.future.done():
        try:
            source = job.future.result()
            complete_import(st.session_state["pipeline"].repository, source,
                st.session_state.pop("import_return_workspace", "Import"), st.session_state.pop("import_project_name", ""))
        except Exception as exc:
            st.session_state["import_error"] = str(exc) if isinstance(exc, (ValueError, OSError)) else "Download failed. Check dependencies and retry."
        del st.session_state["download_job"]
        st.rerun()


def complete_import(repo, source, destination, project_name=""):
    if destination == "Projects":
        if project_name.strip():
            repo.name_project(source["id"], project_name)
        st.session_state["create_project"] = False
    st.session_state["import_notice"] = f"Ready: {project_name.strip() or source['title']}"
    st.session_state["manual_source"] = source["id"]
    from auto_clip.ui.workflow import queue_navigation
    queue_navigation(destination, source["id"])


def import_panel(settings, repo, *, return_workspace="Import", project_name=""):
    with st.container():
        if notice := st.session_state.pop("import_notice", None):
            st.success(notice)
        if error := st.session_state.pop("import_error", None):
            st.error(error)
        youtube, local = st.tabs(["YouTube URL", "Input videos folder"])
        with youtube:
            url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…")
            authorized = st.checkbox("I have permission to download, edit and redistribute this video", key="download_authorized")
            busy = "download_job" in st.session_state
            if st.button("Download MP4 and add to library", disabled=busy or not authorized or not url.strip(), type="primary"):
                # Validate before creating a background task or making network requests.
                from auto_clip.services.ingestion import youtube_id
                try:
                    youtube_id(url.strip())
                    st.session_state["download_job"] = DownloadJob(YouTubeDownloadService(settings, repo), url, authorized)
                    st.session_state["import_return_workspace"] = return_workspace
                    st.session_state["import_project_name"] = project_name
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            st.caption("Downloads and merges video/audio with the project's FFmpeg. No terminal command is needed.")
        with local:
            folder = settings.input_dir.resolve()
            st.code(str(folder), language=None)
            if st.button("Open input videos folder"):
                if os.name == "nt":
                    os.startfile(folder)
                else:
                    st.info(f"Open this folder in your file manager: {folder}")
            st.button("Refresh video list")
            files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS),
                           key=lambda p: p.name.lower())
            if files:
                chosen = st.selectbox("Video in input_videos", files, format_func=lambda p: p.name)
                if st.checkbox("Preview input video"):
                    st.video(str(chosen))
                permission = st.checkbox("I have permission to edit and redistribute this file", key="local_authorized")
                if st.button("Add selected file to library", disabled=not permission):
                    try:
                        metadata_path = chosen.with_suffix(".source.json")
                        metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
                        with st.spinner("Importing local video…"):
                            source = IngestionService(settings, repo).import_local(chosen, permission,
                                metadata.get("source_url"), metadata)
                        complete_import(repo, source, return_workspace, project_name)
                        st.rerun()
                    except (ValueError, OSError) as exc:
                        st.error(str(exc))
            else:
                st.info("Place videos here or download one from the YouTube URL tab.")
