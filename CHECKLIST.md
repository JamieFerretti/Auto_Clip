# Auto_Clip implementation checklist

## Phase 1 — Core engine

- [x] Inspect workspace and hardware; scaffold modular Python package.
- [x] Configuration, dependency diagnostics, Windows PowerShell startup.
- [x] Foreground editor supervisor, bounded Ctrl+C cleanup, explicit stop command and process-identity checks.
- [x] YouTube URL validation and optional public source metadata.
- [x] Authorized local import and bounded HTTPS direct media import.
- [x] Authorized YouTube URL download in the app, managed FFmpeg merging, completed MP4 validation and library registration.
- [x] Input-folder browser, media preview, Explorer shortcut and local import without terminal commands.
- [x] Background download progress, per-video download lock, cached completed downloads and local yt-dlp/FFmpeg integration test.
- [x] Content-addressed source cache; persistent SQLite source and clip records.
- [x] Faster-Whisper word and segment timestamps, JSON cache, CUDA/CPU fallback.
- [x] Responses API Structured Outputs with Pydantic validation and explicit paid-call authorization.
- [x] Bounded transcript chunks with context, request/output limits, recoverable chunk caches.
- [x] Timestamp support checks, duration constraints, overlap filtering, transcript-derived excerpts.
- [x] Persist clip selection, rejection and restoration through CLI.
- [x] FFmpeg extraction and basic center-cropped vertical MP4 rendering; NVENC/CPU fallback.
- [x] FFprobe output validation and render caching.
- [x] Unit tests with mocked external API and transcription calls.
- [x] Real speech smoke test: 22 word timestamps using CPU fallback; real NVENC vertical render.
- [ ] Complete a real speech-to-highlight run with authorized user footage and explicitly authorized API use.

## Phase 2 — Review and editing (in progress)

- [x] Focused localhost Streamlit clip editor with existing-clip selector and manual clip creation.
- [x] Center/manual crop plus Facecam + Gameplay mode, independent crop/zoom, configurable 30/70 split.
- [x] Exact source rectangles and final-composition previews using the render geometry.
- [x] Draggable/resizable source-frame boxes for manual and independent facecam/gameplay crops; sliders remain available.
- [x] Native browser verification of mouse controls, persistence and rendered-output agreement.
- [x] Per-clip settings, creator crop presets, render and upload approval invalidation.
- [x] Word-timed automatic captions and watermark with independent output placement.
- [x] Local transcription button and AI clip suggestion controls with explicit paid-call authorization.
- [x] Background AI analysis, optional automatic local rendering, saved scores/reasons and rendered clip playback.
- [x] Seven production workspaces: Projects, Import, Discover, Editor, Review, Publish placeholder and Settings.
- [x] Footage-scoped Previous/Next navigation, timeline/score ordering, unreviewed/kept/Trash filters and persistent keep decisions.
- [x] Recoverable clip deletion/restoration preserving crops, history and rendered assets; rendered MP4 downloads.
- [x] Durable per-request/video/day token and USD estimates with a default $0.50 daily guard.
- [x] Atomic budget reservations, concurrent-request deduplication, cache recovery, three-attempt caps and explicit expensive-batch confirmation.
- [x] Dashboard spending totals and usage breakdowns; CLI usage report; fail-closed unknown pricing.
- [x] Pixel comparison of preview/render, fallback tests, and Streamlit save/preset/reopen tests.
- [x] Project cards, cached lightweight candidate cards, source context and multi-clip selection.
- [x] Homepage project creation with optional names, confirmed deletion, recoverable Project Trash and restoration without erasing media or API spending history.
- [x] Visual range handles, numeric trim fallback, source playback and exact composition geometry.
- [ ] Editable captions with clip-relative word timing, presets, ASS burn-in.
- [x] Editable metadata, atomic clip saves and distinct selected/rendered/publishing-approved states.
- [x] Conventional clip library/crop/vertical-preview/inspector layout, with a single rendered playback area and sound control.
- [x] Global branding presets and default Prime Clips watermark for new clips; opt-out in Settings.
- [x] Review queue, local batch rendering, final approval and explicit unavailable publishing placeholders.
- [x] Session drafts across inspector tabs, unsaved navigation guard, stale render hiding and persistent creator presets.
- [ ] Blurred background framing.

## Phase 3 — Publishing

- [x] Local combined MP4 download from Publish, with persistent ordering, inclusion/exclusion, random shuffle and chronological reset.
- [x] Back-to-back H.264/AAC assembly with audio/silent-clip alignment, ordered caching and NVENC/CPU fallback.

- [ ] Official Google OAuth, least privileged scopes, protected local tokens, disconnect.
- [ ] Channel display, final review, explicit upload approval; default private.
- [ ] Resumable uploads, duplicate prevention, declarations, upload history.
- [ ] Verify current YouTube metadata limits and account restrictions.
- [ ] Private upload test with explicit user authorization.

## Phase 4 — Reliability and improvements

- [ ] Lightweight local worker and persisted job progress beyond current stage recovery.
- [ ] Batch rendering/upload workflows and detailed activity logs.
- [ ] User-configurable caption presets and settings UI.
- [ ] Optional face framing after manual crop works reliably.

Phase 1 includes early reliability measures to protect paid requests and long processing steps. The full MVP is not complete until editing and publishing are implemented and tested.

## Entertainment selection improvement

- [x] Audit existing short clips and identify missing short-clip opt-in and selection provenance.
- [x] Strict default 20–60 second policy across proposal/refinement/cache/persistence/render stages.
- [x] Funny moments + streamer reactions default; eight configurable modes and custom instructions.
- [x] Moment-first prompt with complete setup/payoff evidence, sentence boundaries, context-aware bounded chunks, and zero-result support.
- [x] Eight individual scores, mode-specific local weighting, silence/context/cutscene penalties and attribution uncertainty.
- [x] Persist prompt/options provenance; label legacy results without deleting older work.
- [x] Optional cached local RMS/change/word-rate cues with explicit classification limits.
- [x] SQLite feedback and bounded creator/mode feedback counts in future prompts.
- [x] Manual prompt/model comparison workflow, saved run reports and JSON report export.
- [x] Preserve API cost guards, retries, caches, interactive crops, captions, overlays and GPU/CPU rendering.
- [ ] Human evaluation of new prompts/models on authorized real footage with explicitly approved API spending.
- [ ] Reliable laughter/shouting event classifiers, if evaluation justifies their extra runtime/model dependencies.
- [ ] Optional local facecam landmark/motion analysis and separately budgeted selective vision calls after transcript/audio evaluation.
