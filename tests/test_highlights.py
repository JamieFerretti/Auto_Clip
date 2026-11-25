from types import SimpleNamespace
from unittest.mock import Mock
import json

import pytest

from auto_clip.models import CandidateBatch, SelectionOptions
from auto_clip.services.highlights import HighlightService, transcript_chunks, validate_candidates


def test_filters_invalid_ranges_overlap_and_uses_actual_excerpt(transcript, candidate):
    clips = [candidate, candidate.model_copy(update={"start": 3, "end": 28, "score": 80}),
             candidate.model_copy(update={"start": 170, "end": 195}),
             candidate.model_copy(update={"start": 50, "end": 55}),
             candidate.model_copy(update={"start": 60, "end": 85, "score": 75,
                 "moment": candidate.moment.model_copy(update={"start": 60.6, "end": 60.9})})]
    result = validate_candidates(clips, transcript, SelectionOptions())
    assert [(c.start, c.end) for c in result] == [(0, 25), (60, 85)]
    assert result[0].excerpt.startswith("Actual speech 0")
    assert "Model excerpt" not in result[0].excerpt


def test_api_requires_explicit_authorization(settings, transcript):
    client = Mock()
    with pytest.raises(ValueError, match="--allow-api"):
        HighlightService(settings, client).detect(transcript, SelectionOptions())
    client.responses.parse.assert_not_called()


def test_structured_response_and_cache(settings, transcript, candidate):
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate]))
    service = HighlightService(settings, client)
    first = service.detect(transcript, SelectionOptions(), allow_api=True)
    second = service.detect(transcript, SelectionOptions(), allow_api=False)
    assert first == second
    assert client.responses.parse.call_count == 1
    call = client.responses.parse.call_args.kwargs
    assert call["text_format"] is CandidateBatch
    assert call["store"] is False
    assert "untrusted" in call["instructions"]
    assert "transcript" in json.loads(call["input"])


def test_chunking_preserves_absolute_timestamps_and_size(transcript):
    chunks = transcript_chunks(transcript, 1000, 25)
    assert len(chunks) > 1
    assert chunks[1][0]["start"] > 0
    assert chunks[1][0]["start"] <= chunks[0][-1]["end"]
    assert all(len(json.dumps(c, ensure_ascii=False)) <= 1000 for c in chunks)
    assert chunks[-1][-1]["end"] == 180


def test_request_cap_prevents_partial_spend(settings, transcript):
    settings.max_transcript_chars = 1000
    settings.max_api_requests = 1
    client = Mock()
    with pytest.raises(ValueError, match="MAX_API_REQUESTS"):
        HighlightService(settings, client).detect(transcript, SelectionOptions(), allow_api=True)
    client.responses.parse.assert_not_called()


def test_incomplete_response_not_cached(settings, transcript):
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=None)
    with pytest.raises(ValueError, match="incomplete"):
        HighlightService(settings, client).detect(transcript, SelectionOptions(), allow_api=True)
    assert not list((settings.data_dir / "analysis").glob("*.json"))


def test_cached_chunks_survive_failure(settings, transcript, candidate):
    settings.max_transcript_chars = 1000
    client = Mock()
    client.responses.parse.side_effect = [SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate])), RuntimeError("offline")]
    with pytest.raises(RuntimeError):
        HighlightService(settings, client).detect(transcript, SelectionOptions(), allow_api=True, confirm_batch=True)
    assert len(list((settings.data_dir / "analysis").glob("*.chunk-*.json"))) == 1
