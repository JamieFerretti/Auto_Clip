# Auto_Clip verification — November 24, 2026

Tested on Windows with Python 3.12.1 (installed outside PATH), NVIDIA RTX 4060, driver 617.42. Python 3.11 is the target but was not installed here, so it has not been directly tested.

## Results

- `python -m pytest -q`: 26 tests passed, including actual FFmpeg integration tests.
- `python -m pip check`: no broken requirements.
- PowerShell startup script: successfully displayed diagnostics.
- `python -m compileall -q auto_clip scripts`: passed.
- Real local transcription: tiny Whisper model, 22 timestamped words from the [Whisper JFK speech fixture](https://github.com/openai/whisper/blob/main/tests/jfk.flac).
- CUDA transcription attempt failed with the current runtime setup; the service recovered using CPU int8 inference.
- Actual NVENC rendering succeeded. FFprobe validated 1080 × 1920 H.264/yuv420p output with audio and expected duration.
- CPU rendering and cached-render reuse passed integration tests.
- Real Faster-Whisper audio decoding is covered by the FFmpeg integration test to catch PyAV API incompatibilities.

The downloaded public-domain speech fixture, tiny model weights, source video, and verified vertical MP4 are in ignored `data/` storage. The final sample is `data/smoke/verified_vertical.mp4`. Portable FFmpeg 9.1 is under ignored `.tools/`. Dependencies are installed in `.venv/`.

## Limits

- No OpenAI key is configured. Responses API calls were mocked; no paid API request was made.
- The complete real speech → live AI highlights workflow remains unverified until authorized footage, an API key and explicit paid-call authorization are supplied.
- No YouTube authentication or uploads were attempted. Publishing remains unimplemented; the Streamlit editor was added in the extension described below.
- Transcription quality was checked only with the small English fixture, not long-form user footage.
- The real speech check found an incompatibility between Faster-Whisper 1.2 and installed PyAV 19. Requirements now constrain PyAV below 17; the working environment uses 16.1.0.

## Split-screen editor extension

- Split-screen extension suite at that stage: **35 tests passed**, including Streamlit AppTest interaction flows.
- Real 1080 × 1920 split-screen PNG previews compared against decoded H.264 frames at 30/70 and 45/55 ratios. Mean absolute channel error stayed below 2/255, allowing expected lossy compression.
- Independent facecam pan/zoom, exact panel boundaries, even pixel dimensions, source crop rectangle generation, and source audio presence passed.
- Automatic ASS captions and a PNG watermark were composed after stacking; independent final-output positions and preview/render agreement passed.
- Nonzero clip-start caption timing and ASS control syntax sanitization passed.
- Per-clip persistence, creator preset isolation, settings preservation, render invalidation, and approval clearing passed.
- A forced NVENC encoder failure retried successfully with libx264. A separate synthetic split-screen sample rendered successfully using actual NVENC.
- Streamlit editor save/reset/apply preset/reopen flows passed without application errors.
- A visual preview and sample render are saved in ignored `data/split-screen-demo/`. These use a synthetic test pattern, not creator footage.

YouTube publishing is still absent in this checkout. Caption and watermark composition are now implemented; advanced caption text editing and the broader dashboard remain outstanding. No paid API calls or uploads were made for this extension.

## YouTube URL import extension

- YouTube import extension suite: **43 tests passed**; dependency checks, bytecode compilation and Git ignore verification passed.

## Local caption transcription control

- Added independent pipeline and CLI transcription plus an editor **Transcribe video** button.
- Source audio is checked before model loading; successful transcripts are persisted for all clips of that source.
- Streamlit AppTest verifies enabling captions before transcription keeps a usable framing preview, gates rendering, generates and persists word timestamps through mocked speech inference, reuses the cache, and renders a real captioned MP4 without calling highlight detection.

## Dashboard AI clipping

- AI analysis is now exposed in the app with source selection, count/duration controls, explicit paid-call authorization and cache-only use.
- Tests mock OpenAI and speech inference while using real SQLite persistence, cache validation, FFmpeg rendering and the Streamlit controls. No real API credits were spent.
- Tests cover missing-key/invalid-duration gating, consent before API invocation, automatic rendering of only the current analysis results, cached reruns without paid authorization, skipping rejected clips, partial render failures and SDK error messages that do not expose credentials.
- Repeated candidates now reuse the existing database row ID even when historical ID generation or integer/float timestamp representation differs, preserving decisions and avoiding duplicate-interval foreign key failures.
- The app retains rendered-video playback across UI reruns. Live model access and billing remain unverified until the user explicitly starts analysis.

## API cost safeguards

- Full suite: **69 tests passed**. Dependency checks, bytecode compilation and whitespace checks passed.
- Mocked-request tests verify actual token accounting, cached-input discounts, per-video/day totals, default/zero/tiny budgets, unknown pricing and explicit overrides.
- Real SQLite concurrency tests verify budget reservation isolation and duplicate in-flight request prevention.
- Timeout, transient rate-limit, permanent auth failure and quota exhaustion tests verify retry behavior, conservative unknown costs, per-run caps and persistent identical-request caps.
- Tests cover midnight rollover, pending reservations after restart, invalid/refused responses, missing usage, recovery after a JSON cache-write failure, and cached analysis with no budget/authorization.
- Streamlit tests cover spending metrics/breakdowns and disabling paid generation when the budget is exhausted while keeping cache-only processing available.
- Configuration serialization, ledger contents and captured logs are checked for test-secret leakage. OpenAI requests remain mocked; no API credits were spent implementing safeguards.
- A real SDK client with a local mock HTTP transport verifies hidden SDK retries stay disabled and a provider error echoing the test API key is not exposed or logged, even with debug logging configured.

## Interactive crop boxes

- Full suite with the opt-in real-browser test enabled: **73 tests passed**. Dependency, compilation and whitespace checks passed.
- Added a local Streamlit v2 component using pointer events, corner handles, aspect-locked resizing, source-edge clamping and region selection for overlapping boxes.
- Unit tests cover source-coordinate mapping, independent region updates, retaining zoom and size during repeated moves, stale event rejection and invalid input.
- Real headless Chrome tests exercise mouse dragging, corner resizing, saved coordinates after reload, active gameplay selection and facecam independence.
- A crop saved through actual browser interaction is rendered with FFmpeg and compared to the preview. Mean absolute channel error stays below 2/255.
- Manual and Facecam + Gameplay modes use interactive boxes; center crop and the existing sliders remain available. Crop changes use the existing per-clip/preset settings and render invalidation workflow.
- No API requests, paid usage or video downloads are involved in crop interaction or its tests.
- Source extraction is mocked in automated tests; tests do not download real YouTube media.
- An integration test uses the real installed yt-dlp library and real FFmpeg against local separate video/audio fixtures, verifying format selection, stream downloading, MP4 merging, AAC finalization, FFprobe validation, and library registration without network access.
- Other tests cover permission checks, URL validation, progress reporting, completed-download reuse, size limits, failed-download cleanup, duplicate job locks and safe errors.
- Streamlit AppTest covers pasting a URL, mandatory permission confirmation, completed-job handling, source selection, local-folder import, and creating an editable clip.
- Node 24.19.0 is available; the downloader enables installed Node/Deno runtimes. The project's FFmpeg path is passed directly to yt-dlp.
- Environment configuration was corrected so the example's bare `FFMPEG_PATH=ffmpeg` and `FFPROBE_PATH=ffprobe` still discover portable workspace tools. Explicit custom executable paths retain precedence.
- Live YouTube availability depends on the video, network and current extractor support; a full network download was not repeated during this extension.

## Entertainment selection diagnosis and improvement

- Final full suite, including real-browser crop tests: **105 tests passed**. Dependency, compilation and whitespace checks passed. Legacy database upgrade preserves existing short clips, decisions, crop settings and rendered-file references.
- Read-only inspection found seven saved AI-style intervals of 5.94, 6.02, 6.26, 6.42, 7.64, 10.4 and 14.2 seconds. Those cannot pass the old validator with the default 20-second minimum. The old UI/schema permitted sub-20 minimum settings without a separate opt-in, and the original settings were not persisted, so the exact historical range cannot be established. A limited attempt to match common settings to the old file-cache keys found no match; no stronger causal claim is made.
- Added explicit short-clip opt-in and checks at raw proposal, sentence-boundary refinement, cache, database insertion, returned persisted result and AI-render stages. Historical clips/files are retained as legacy records instead of being modified or deleted.
- Default selection now targets funny streamer moments and reactions, requires a specific central moment plus full context/payoff evidence, records attribution uncertainty and computes mode-weighted scores locally. Empty selection is successful and cached, and rejection reasons remain available on cached runs.
- Regression tests cover the exact short-duration cases, near-boundary duration violations, weak scores, missing setup/payoffs, game/cutscene-only candidates, uncertain attribution, silence padding, sentence expansion, small-chunk progress and persisted render-policy corruption.
- UI tests exercise explicit short opt-in, custom instructions, local audio cues, controlled feedback, run reporting, and cache-only behavior after feedback changes, while preserving paid-call and batch confirmation gates.
- A real local WAV/FFmpeg test verifies quiet/volume/change cues and cache reuse. Laughter, shouting and emotion remain unknown; no classifier or paid vision model was added.
- Run/model comparisons retain the shared daily ledger and reject unknown prices. Tests verify that custom rates cannot silently transfer to a different model.
- Semantic entertainment quality and real streamer/NPC attribution remain unverified until the user reviews explicitly authorized real API results. No paid request was made for this change. Optional visual analysis is investigated/documented and deferred pending that evaluation.
