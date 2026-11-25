"""Dashboard controls for explicitly authorized highlight selection and optional rendering."""
from concurrent.futures import Future
import json
from pathlib import Path
from threading import Lock, Thread

import streamlit as st

from auto_clip.models import CandidateBatch, SelectionOptions, Transcript, CLIPPING_MODES
from auto_clip.files import cache_key
from auto_clip.services.highlights import HighlightService
from auto_clip.services.api_budget import UsageLedger, pricing, request_bound, nano, usd, settings_for_model
from auto_clip.services.audio_analysis import AudioAnalysisService, audio_summary


def analysis_error(exc):
    name = type(exc).__name__
    messages = {
        "AuthenticationError": "OpenAI rejected the API key. Check OPENAI_API_KEY in .env and restart the app.",
        "RateLimitError": "OpenAI reported a rate or quota limit. Check API billing and available quota before retrying.",
        "PermissionDeniedError": "Your OpenAI project does not have access to the configured model.",
        "NotFoundError": "The configured OpenAI model was not found. Check OPENAI_MODEL and project access.",
        "BadRequestError": "OpenAI rejected the request. Check that OPENAI_MODEL supports Responses Structured Outputs and the configured token limit.",
        "APIConnectionError": "Could not connect to OpenAI. Check your network connection and retry.",
        "APITimeoutError": "OpenAI timed out. Completed analysis chunks are preserved; retrying may incur charges.",
    }
    # Never display raw SDK errors or request bodies, which can contain secrets.
    return messages.get(name, str(exc) if isinstance(exc, ValueError) else "AI clipping failed. Check model access, connectivity and local dependencies, then retry. Completed results are preserved.")


class AnalysisJob:
    def __init__(self, pipeline, source_id, options, allow_api, render_clips=False, confirm_batch=False, model_override=None):
        self.source_id = source_id
        self.future = Future()
        self.lock = Lock()
        self.message = "Starting local transcription and AI analysis…"

        def progress(message):
            with self.lock:
                self.message = message

        def run():
            try:
                clips = pipeline.analyze(source_id, options, allow_api=allow_api, progress=progress,
                    confirm_batch=confirm_batch, model_override=model_override)
                rendered, failures, skipped = [], [], []
                if render_clips:
                    for index, clip in enumerate(clips):
                        # Re-analysis must not silently restore a rejected clip.
                        if pipeline.repository.clip(clip["id"])["approval"] == "rejected":
                            skipped.append(clip["id"])
                            continue
                        progress(f"Rendering AI clip {index+1}/{len(clips)}…")
                        try:
                            pipeline.repository.decide(clip["id"], "selected")
                            rendered.append(str(pipeline.render_clip(clip["id"], progress=progress)))
                        except Exception as exc:
                            failures.append({"clip_id": clip["id"], "message": analysis_error(exc)})
                self.future.set_result({"clip_ids": [clip["id"] for clip in clips],
                    "rendered": rendered, "failures": failures, "skipped": skipped})
            except Exception as exc:
                self.future.set_exception(exc)

        Thread(target=run, name="auto-clip-ai", daemon=True).start()

    def status(self):
        with self.lock:
            return self.message


@st.fragment(run_every="1s")
def analysis_status():
    job = st.session_state.get("analysis_job")
    if job is None:
        return
    st.info(job.status())
    if job.future.done():
        try:
            result = job.future.result()
            st.session_state["ai_result"] = result
            if result["clip_ids"]:
                st.session_state["editor_clip"] = result["clip_ids"][0]
        except Exception as exc:
            st.session_state["ai_error"] = analysis_error(exc)
        del st.session_state["analysis_job"]
        st.rerun()


def ai_panel(pipeline):
    sources = pipeline.repository.sources()
    with st.expander("AI clip suggestions", expanded=bool(sources)):
        if not sources:
            st.info("Import a source video first, then generate AI clips here.")
            return
        settings = pipeline.settings
        source_ids = [source["id"] for source in sources]
        initial = st.session_state.get("manual_source", source_ids[0])
        source_id = st.selectbox("AI source video", source_ids,
            index=source_ids.index(initial) if initial in source_ids else 0,
            format_func=lambda value: next(source["title"] for source in sources if source["id"] == value), key="ai_source")
        st.caption(f"Model: {settings.openai_model} · API key {'configured' if settings.openai_api_key else 'missing'}. Key presence does not verify account access.")
        run_model = st.text_input("AI model for this run", value=settings.openai_model).strip()
        run_settings = settings_for_model(settings, run_model)
        st.caption("Model comparisons are manual, one explicitly authorized run at a time. Switching models keeps the same shared daily budget. Unknown prices are blocked.")
        if not settings.openai_api_key:
            st.info("Set OPENAI_API_KEY in .env and restart the app to enable uncached AI analysis.")
        modes = st.multiselect("Clipping modes", list(CLIPPING_MODES), default=["funny_moments", "streamer_reactions"],
                               format_func=lambda mode: CLIPPING_MODES[mode], key="ai_selected_modes")
        st.caption("Combine modes to average their scoring priorities, or deselect the defaults to switch categories. Streamer/gaming modes apply stricter cutscene and dialogue checks.")
        custom = st.text_area("Custom selection instructions (optional)", max_chars=4000,
            placeholder="Example: funny failed escapes, sarcastic commentary and the streamer's reaction; skip NPC dialogue.")
        count = st.slider("Number of AI clips", 1, 15, 8)
        st.caption("This is a maximum, not a quota. The AI can return fewer clips or zero rather than selecting weak moments.")
        allow_short = st.checkbox("Allow shorter clips (under 20 seconds)")
        left, right = st.columns(2)
        minimum = left.number_input("Minimum clip length (seconds)", min_value=1 if allow_short else 20, max_value=180, value=20)
        maximum = right.number_input("Maximum clip length (seconds)", min_value=1, max_value=180, value=60)
        with st.expander("Selection quality and context"):
            quality = st.slider("Minimum overall quality", 0, 100, 65)
            confidence = st.slider("Minimum selection confidence", 0, 100, 60)
            before = st.slider("Setup context allowance (seconds)", 0, 30, 8)
            after = st.slider("Reaction context allowance (seconds)", 0, 30, 5)
            audio_cues = st.checkbox("Use local audio cues (experimental)")
            st.caption("Optional volume/change, word-rate and quiet-window cues run locally and are cached. They cannot reliably identify laughter, shouting or emotions; game audio can cause false positives.")
        st.caption(f"Transcribes locally when needed, then sends transcript text to OpenAI. Up to {settings.max_api_requests} total attempts per run, at most {settings.api_retry_attempts} attempts per identical request, capped at {settings.max_output_tokens} output tokens each. Cached results are reused.")
        try:
            options = SelectionOptions(count=count, min_duration=minimum, max_duration=maximum,
                allow_short_clips=allow_short, modes=modes, custom_instructions=custom,
                min_quality_score=quality, min_confidence=confidence, context_before=before, context_after=after,
                use_audio_analysis=audio_cues)
        except ValueError:
            options = None
            st.warning("Choose at least one mode, a valid duration range, and text for Custom instructions mode. Sub-20-second clips need the explicit shorter-clips option.")
        batch_required, quote_error = False, None
        quote = 0
        if options:
            source = next(source for source in sources if source["id"] == source_id)
            try:
                if source["transcript_path"] and Path(source["transcript_path"]).is_file():
                    transcript = Transcript.model_validate_json(Path(source["transcript_path"]).read_text(encoding="utf-8"))
                    feedback = pipeline.repository.feedback_summary(options.modes, source["channel"])
                    editorial_context = {"feedback_counts": feedback} if feedback else {}
                    if audio_cues:
                        cached_audio = AudioAnalysisService(settings).cached(source_id)
                        editorial_context["local_audio"] = audio_summary(cached_audio, transcript) if cached_audio else {"pending_local_summary": "x"*12000}
                        if cached_audio is None:
                            st.caption("Audio cues are not cached yet; the quote includes a conservative summary allowance.")
                    plan = HighlightService(run_settings, editorial_context=editorial_context).plan(transcript, options)
                    quote, batch_required = plan["maximum_nano"], plan["requires_confirmation"]
                    st.caption(f"Conservative run estimate including retries: up to ${usd(quote):.4f} USD. Initial pass: ${usd(plan['first_pass_nano']):.4f}.")
                else:
                    quote = settings.max_api_requests * request_bound("x"*(8192+len(custom.encode("utf-8"))+(12000 if audio_cues else 0)), "x"*(settings.max_transcript_chars*4+2048),
                        CandidateBatch.model_json_schema(), settings.max_output_tokens, pricing(run_settings))
                    batch_required = settings.max_api_requests > 1 or quote >= nano(settings.expensive_batch_usd)
                    st.caption(f"Transcript not ready. Conservative configured run maximum: ${usd(quote):.4f} USD. Exact batch checks run after local transcription.")
            except ValueError as exc:
                quote_error = str(exc)
                st.warning(quote_error)
        permitted = st.checkbox("I authorize paid OpenAI API requests for this analysis", key="ai_authorized")
        confirmation = False
        if batch_required:
            confirmation = st.checkbox("I confirm this multi-request or expensive batch within the daily limit",
                key="ai_batch:"+cache_key([source_id, options.model_dump(), run_model, quote, settings.daily_api_limit_usd.__str__()]))
        auto_render = st.checkbox("Also render suggested clips automatically", key="ai_auto_render")
        if auto_render:
            st.caption("New clips use center crop. Previously edited clips keep their settings; rejected clips are skipped. You can adjust framing afterward. Nothing is uploaded.")
        busy = "analysis_job" in st.session_state
        valid = options is not None
        if not valid:
            st.warning("Maximum clip length must be at least the minimum.")
        budget_available = UsageLedger(settings).summary()["remaining"] > 0
        if not budget_available:
            st.warning("Daily API budget exhausted or reserved. Cached analysis is still available.")
        generate = st.button("Generate AI clips", disabled=busy or not valid or not permitted or not settings.openai_api_key
                             or not budget_available or quote_error is not None or (batch_required and not confirmation), type="primary")
        cached = st.button("Use cached AI analysis only", disabled=busy or not valid)
        if generate or cached:
            st.session_state["analysis_job"] = AnalysisJob(pipeline, source_id, options,
                allow_api=bool(generate and permitted), render_clips=auto_render, confirm_batch=confirmation,
                model_override=run_model)
            st.session_state.pop("ai_result", None)
            st.session_state.pop("ai_error", None)
            st.rerun()
        analysis_status()
        if error := st.session_state.get("ai_error"):
            st.error(error)
        if result := st.session_state.get("ai_result"):
            st.success(f"Generated {len(result['clip_ids'])} clip suggestions; rendered {len(result['rendered'])} MP4 files.")
            if not result["clip_ids"]:
                st.info("No current suggestions met the quality and timing rules. Any clips still visible in the sidebar are older saved work, not new selections.")
            for failure in result["failures"]:
                st.warning(f"Clip {failure['clip_id'][:8]}: {failure['message']}")
            if result["skipped"]:
                st.caption(f"Skipped {len(result['skipped'])} previously rejected clips.")
            if result["rendered"]:
                st.caption(f"Rendered files: {settings.data_dir / 'rendered'}")
        clips = pipeline.repository.clips(source_id)
        if clips:
            st.markdown("**Saved clips for this source**")
            st.dataframe([{"Title": json.loads(clip["payload"])["title"], "Start (s)": clip["start"],
                "End (s)": clip["end"], "Duration (s)": round(clip["end"]-clip["start"], 2),
                "Overall score": clip["score"], "Why selected": json.loads(clip["payload"])["reason"],
                "Origin": clip["origin"], "Prompt": clip["prompt_version"] or "Legacy / unknown",
                "Within current duration range": minimum <= clip["end"]-clip["start"] <= maximum,
                "Review": clip["approval"], "Render": clip["render_status"]} for clip in clips], hide_index=True)
            st.caption("AI scores are subjective rankings. Select a clip in the sidebar to review its framing and render. Manual clips can also appear in this list.")
        runs = pipeline.repository.analysis_runs(source_id)
        if runs:
            with st.expander("Compare analysis runs / evaluation"):
                st.caption("Compare saved runs on this source by changing modes, custom instructions or AI model for this run, then analyzing again with explicit authorization. Cached runs cost nothing new. No automatic A/B API calls are made.")
                st.dataframe([{"Run": run["id"][:8], "Model": run["report"].get("model"),
                    "Prompt": run["report"].get("prompt_version"), "Modes": ", ".join(run["report"].get("options", {}).get("modes", [])),
                    "Accepted": run["report"].get("accepted_count", 0), "Rejected": len(run["report"].get("rejected", [])),
                    "Mean score": run["report"].get("mean_quality_score"), "Duration compliant": run["report"].get("duration_compliance"),
                    "Seconds": run["report"].get("processing_seconds"), "New API USD": float(usd(run["report"].get("api_cost_nano", 0))),
                    "User good / rated": f"{sum(label == 'Good clip' for label in pipeline.repository.feedback_for_clips(run['clip_ids']).values())} / {len(pipeline.repository.feedback_for_clips(run['clip_ids']))}",
                    "Cache hit": run["report"].get("cache_hit")} for run in runs], hide_index=True)
                chosen = st.selectbox("Evaluation run", [run["id"] for run in runs], format_func=lambda value: value[:8])
                report = next(run["report"] for run in runs if run["id"] == chosen)
                st.json(report)
                st.download_button("Download evaluation report", json.dumps(report, ensure_ascii=False, indent=2),
                    file_name=f"evaluation-{chosen[:8]}.json", mime="application/json")
