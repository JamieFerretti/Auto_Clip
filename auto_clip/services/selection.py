"""Local quality ranking and boundary checks. Scores are editorial, not predictions."""
import re

from auto_clip.models import Candidate

SCORE_FIELDS = ("humour", "entertainment", "streamer_reaction", "opening_hook", "standalone_context", "payoff", "pacing", "confidence")
WEIGHTS = {
    "funny_moments": (25, 20, 15, 5, 10, 15, 5, 5),
    "streamer_reactions": (10, 20, 30, 5, 10, 10, 5, 10),
    "gaming_highlights": (5, 25, 15, 10, 10, 15, 10, 10),
    "storytelling": (5, 15, 5, 10, 20, 25, 10, 10),
    "controversial_opinions": (0, 15, 5, 20, 25, 10, 10, 15),
    "educational": (0, 10, 0, 10, 30, 20, 10, 20),
    "general": (10, 20, 10, 10, 15, 15, 10, 10),
    "custom": (10, 20, 10, 10, 15, 15, 10, 10),
}


def duration_valid(start, end, options, source_duration):
    return (0 <= start < end <= source_duration and
            options.min_duration <= end-start <= options.max_duration and
            (options.allow_short_clips or end-start >= 20))


def speech_stats(transcript, start, end):
    # Merge speech intervals rather than counting overlapping words twice.
    intervals = sorted((max(start, word.start), min(end, word.end))
        for segment in transcript.segments for word in segment.words
        if word.end > start and word.start < end)
    if not intervals:
        intervals = sorted((max(start, s.start), min(end, s.end)) for s in transcript.segments
                           if s.end > start and s.start < end)
    merged = []
    for a, b in intervals:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    spoken = sum(b-a for a, b in merged)
    cursor, longest = start, 0
    for a, b in merged:
        longest, cursor = max(longest, a-cursor), max(cursor, b)
    longest = max(longest, end-cursor)
    return {"speech_fraction": spoken/(end-start), "longest_silence": longest}


def sentence_boundaries(transcript):
    words = sorted((word for segment in transcript.segments for word in segment.words), key=lambda word: word.start)
    if words:
        starts, ends = [words[0].start], []
        for index, word in enumerate(words):
            gap = index+1 < len(words) and words[index+1].start-word.end >= 1.0
            if re.search(r"[.!?…][\"'”’)\]]*$", word.text.strip()) or gap or index == len(words)-1:
                ends.append(word.end)
                if index+1 < len(words):
                    starts.append(words[index+1].start)
        return starts, ends
    return [s.start for s in transcript.segments], [s.end for s in transcript.segments]


def align_boundaries(candidate, transcript, options):
    starts, ends = sentence_boundaries(transcript)
    # Expand only. Never truncate a setup/payoff to force a proposal into range.
    start = max((value for value in starts if value <= candidate.start+0.001), default=candidate.start)
    end = min((value for value in ends if value >= candidate.end-0.001), default=candidate.end)
    if candidate.start-start > options.context_before or end-candidate.end > options.context_after:
        return None
    if not duration_valid(start, end, options, transcript.duration):
        return None
    return candidate.model_copy(update={"start": start, "end": end})


def score_candidate(candidate, options, stats):
    scores, moment = candidate.scores, candidate.moment
    weights = [sum(WEIGHTS[mode][index] for mode in options.modes)/len(options.modes) for index in range(8)]
    base = sum(getattr(scores, field)*weight for field, weight in zip(SCORE_FIELDS, weights))/100
    penalty = max(0, 0.65-stats["speech_fraction"])*30 + max(0, stats["longest_silence"]-3)*2
    penalty += max(0, 60-scores.payoff)*0.25 + max(0, 60-scores.standalone_context)*0.25
    streamer_modes = bool(set(options.modes) & {"funny_moments", "streamer_reactions", "gaming_highlights"})
    if streamer_modes:
        penalty += moment.cutscene_probability*25
        if moment.dialogue_source == "uncertain":
            penalty += 8
    return max(0, min(100, round(base-penalty)))


def select_candidates(candidates, transcript, options):
    accepted, rejected = [], []

    def reject(clip, reason):
        rejected.append({"start": clip.start, "end": clip.end, "title": clip.title, "reason": reason})

    for raw in candidates:
        clip = Candidate.model_validate(raw)
        if not duration_valid(clip.start, clip.end, options, transcript.duration):
            reject(clip, "duration_or_source_bounds")
            continue
        if clip.scores is None or clip.moment is None:
            reject(clip, "missing_quality_evidence")
            continue
        moment = clip.moment
        if not (clip.start <= moment.start < moment.end <= clip.end) or not moment.description.strip():
            reject(clip, "invalid_central_moment")
            continue
        if not moment.complete_context or not moment.complete_payoff or not moment.setup.strip() or not moment.payoff.strip():
            reject(clip, "incomplete_setup_or_payoff")
            continue
        gaming = bool(set(options.modes) & {"funny_moments", "streamer_reactions", "gaming_highlights"})
        if gaming and (moment.dialogue_source == "game" or moment.cutscene_probability >= 0.75):
            reject(clip, "suspected_game_or_cutscene_only")
            continue
        segments = [s for s in transcript.segments if s.end > clip.start and s.start < clip.end]
        if not segments or not any(s.start-0.25 <= moment.start < s.end+0.25 for s in segments):
            reject(clip, "moment_not_supported_by_transcript")
            continue
        clip = align_boundaries(clip, transcript, options)
        if clip is None:
            reject(raw, "sentence_boundary_or_duration_conflict")
            continue
        # Recheck after boundary refinement; this is also used for cached responses.
        if not duration_valid(clip.start, clip.end, options, transcript.duration):
            reject(clip, "duration_after_boundary_refinement")
            continue
        stats = speech_stats(transcript, clip.start, clip.end)
        if stats["speech_fraction"] < 0.35 or stats["longest_silence"] > max(8, clip.duration*0.4):
            reject(clip, "excessive_silence")
            continue
        score = score_candidate(clip, options, stats)
        if clip.scores.confidence < options.min_confidence or score < options.min_quality_score:
            reject(clip, "below_quality_or_confidence_threshold")
            continue
        segments = [s for s in transcript.segments if s.end > clip.start and s.start < clip.end]
        words = [word.text.strip() for segment in segments for word in segment.words
                 if word.end > clip.start and word.start < clip.end]
        excerpt = " ".join(words) if words else " ".join(s.text.strip() for s in segments)
        warnings = []
        if gaming and moment.dialogue_source == "uncertain":
            warnings.append("Transcript-only speaker attribution is uncertain; review the source video")
        accepted.append(clip.model_copy(update={"score": score, "excerpt": excerpt, "warnings": warnings}))
    chosen = []
    for clip in sorted(accepted, key=lambda item: item.score, reverse=True):
        if any(max(0, min(clip.end, other.end)-max(clip.start, other.start))/min(clip.duration, other.duration) > 0.25 for other in chosen):
            reject(clip, "excessive_overlap")
        elif len(chosen) >= options.count:
            reject(clip, "requested_count_limit")
        else:
            chosen.append(clip)
    return chosen, rejected
