from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
import json
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest

from auto_clip.models import CandidateBatch, SelectionOptions
from auto_clip.services.api_budget import (APIRequestError, CostProtectionError, ProtectedRequests,
    UsageLedger, nano, pricing, request_bound, usd)
from auto_clip.services.highlights import HighlightService


def response(candidate, incoming=1000, cached=200, outgoing=100):
    return SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate]), usage=SimpleNamespace(
        input_tokens=incoming, input_tokens_details=SimpleNamespace(cached_tokens=cached), output_tokens=outgoing))


def submit(guard, client, video="video"):
    return guard.submit(client, video, "Instructions", "Transcript", CandidateBatch.model_json_schema(), CandidateBatch)


def test_records_token_usage_cached_discount_and_video_day_totals(settings, candidate):
    client = Mock()
    client.responses.parse.return_value = response(candidate)
    guard = ProtectedRequests(settings)
    submit(guard, client)
    expected = nano(Decimal("0.000195"))  # 800*.15 + 200*.075 + 100*.60 per million.
    row = guard.ledger.rows()[0]
    assert row["input_tokens"] == 1000 and row["cached_input_tokens"] == 200 and row["output_tokens"] == 100
    assert row["cost_nano"] == expected and row["status"] == "complete"
    assert guard.ledger.summary()["today"] == expected
    assert guard.ledger.summary("video")["total"] == expected
    assert guard.ledger.summary("another video")["requests"] == 0
    assert client.responses.parse.call_args.kwargs["service_tier"] == "default"
    # Ledger cache survives process/service recreation, independent of file caches.
    submit(ProtectedRequests(settings), client)
    assert client.responses.parse.call_count == 1


def test_default_daily_limit_and_unknown_pricing_fail_closed(settings, candidate):
    assert settings.daily_api_limit_usd == Decimal("0.50")
    settings.openai_model = "unpriced-model"
    client = Mock()
    with pytest.raises(CostProtectionError, match="Unknown model pricing"):
        submit(ProtectedRequests(settings), client)
    client.responses.parse.assert_not_called()
    settings.api_input_usd_per_million = Decimal("1")
    with pytest.raises(CostProtectionError, match="both"):
        pricing(settings)
    settings.api_output_usd_per_million = Decimal("3")
    assert pricing(settings) == (Decimal("1"), Decimal("1"), Decimal("3"))


@pytest.mark.parametrize("limit", ["0", "0.000000001"])
def test_budget_blocks_before_client_is_called(settings, limit):
    settings.daily_api_limit_usd = Decimal(limit)
    client = Mock()
    with pytest.raises(CostProtectionError, match="Daily API limit"):
        submit(ProtectedRequests(settings), client)
    client.responses.parse.assert_not_called()
    assert UsageLedger(settings).rows() == []


def test_atomic_reservations_prevent_concurrent_overspend(settings):
    ledger = UsageLedger(settings)

    def reserve(key):
        try:
            return ledger.reserve(key, key, nano("0.30"), pricing(settings))[0]
        except CostProtectionError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, ["one", "two"]))
    assert sum(value is not None for value in results) == 1
    assert ledger.summary()["held"] == nano("0.30")
    assert ledger.summary()["remaining"] == nano("0.20")


def test_concurrent_identical_analysis_is_not_billed_twice(settings, candidate):
    entered, release = Event(), Event()
    client = Mock()

    def slow_response(**kwargs):
        entered.set()
        assert release.wait(timeout=5)
        return response(candidate)

    client.responses.parse.side_effect = slow_response
    guard = ProtectedRequests(settings)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(submit, guard, client)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(CostProtectionError, match="in progress"):
                submit(ProtectedRequests(settings), client)
        finally:
            release.set()
        assert first.result(timeout=5).clips
    assert client.responses.parse.call_count == 1


def test_retry_cap_persists_across_runs_and_sdk_errors_are_not_exposed(settings):
    error = type("APITimeoutError", (Exception,), {})
    client = Mock()
    client.responses.parse.side_effect = error("secret-api-key")
    guard = ProtectedRequests(settings, sleep=lambda seconds: None)
    with pytest.raises(APIRequestError) as caught:
        submit(guard, client)
    assert "secret-api-key" not in str(caught.value)
    assert client.responses.parse.call_count == 3
    rows = guard.ledger.rows()
    assert len(rows) == 3 and all(row["status"] == "uncertain" for row in rows)
    assert all(row["cost_nano"] == row["reserved_nano"] for row in rows)
    with pytest.raises(CostProtectionError, match="attempt"):
        submit(ProtectedRequests(settings, sleep=lambda seconds: None), client)
    assert client.responses.parse.call_count == 3


def test_budget_is_checked_for_each_retry(settings):
    error = type("APITimeoutError", (Exception,), {})
    rates = pricing(settings)
    bound = request_bound("Instructions", "Transcript", CandidateBatch.model_json_schema(), settings.max_output_tokens, rates)
    settings.daily_api_limit_usd = usd(bound)
    client = Mock()
    client.responses.parse.side_effect = error("not logged")
    with pytest.raises(CostProtectionError, match="Daily API limit"):
        submit(ProtectedRequests(settings, sleep=lambda seconds: None), client)
    assert client.responses.parse.call_count == 1


def test_run_request_cap_counts_retry_attempts(settings):
    settings.max_api_requests = 2
    error = type("APIConnectionError", (Exception,), {})
    client = Mock()
    client.responses.parse.side_effect = error("not logged")
    with pytest.raises(CostProtectionError, match="MAX_API_REQUESTS"):
        submit(ProtectedRequests(settings, sleep=lambda seconds: None), client)
    assert client.responses.parse.call_count == 2


def test_permanent_auth_failure_does_not_retry(settings):
    error = type("AuthenticationError", (Exception,), {})
    failure = error("secret-api-key")
    failure.status_code = 401
    client = Mock()
    client.responses.parse.side_effect = failure
    guard = ProtectedRequests(settings, sleep=lambda seconds: None)
    with pytest.raises(APIRequestError):
        submit(guard, client)
    assert client.responses.parse.call_count == 1
    assert guard.ledger.summary()["today"] == 0
    assert guard.ledger.rows()[0]["status"] == "rejected"


def test_transient_rate_limit_retries_and_succeeds(settings, candidate):
    error = type("RateLimitError", (Exception,), {})
    failure = error("private response")
    failure.status_code = 429
    client = Mock()
    client.responses.parse.side_effect = [failure, response(candidate)]
    guard = ProtectedRequests(settings, sleep=lambda seconds: None)
    assert submit(guard, client).clips
    assert client.responses.parse.call_count == 2
    assert guard.ledger.summary()["held"] == 0


def test_incomplete_response_records_usage_and_cannot_repeat_charge(settings, candidate):
    client = Mock()
    incomplete = response(candidate)
    incomplete.output_parsed = None
    client.responses.parse.return_value = incomplete
    guard = ProtectedRequests(settings)
    with pytest.raises(CostProtectionError, match="incomplete"):
        submit(guard, client)
    assert guard.ledger.rows()[0]["input_tokens"] == 1000
    with pytest.raises(CostProtectionError, match="unusable"):
        submit(ProtectedRequests(settings), client)
    assert client.responses.parse.call_count == 1


def test_missing_usage_keeps_conservative_cost_but_result_is_cached(settings, candidate):
    client = Mock()
    client.responses.parse.return_value = SimpleNamespace(output_parsed=CandidateBatch(clips=[candidate]))
    guard = ProtectedRequests(settings)
    submit(guard, client)
    row = guard.ledger.rows()[0]
    assert row["input_tokens"] is None and row["cost_nano"] == row["reserved_nano"]
    submit(ProtectedRequests(settings), client)
    assert client.responses.parse.call_count == 1


def test_budget_rollover_and_pending_holds_survive_restart(settings):
    zone = ZoneInfo("America/Toronto")
    now = [datetime(2026, 11, 24, 23, 59, tzinfo=zone)]
    ledger = UsageLedger(settings, now=lambda: now[0])
    settled, _ = ledger.reserve("settled", "video", nano("0.20"), pricing(settings))
    ledger.finish(settled, "uncertain")
    ledger.reserve("pending", "video", nano("0.10"), pricing(settings))
    assert ledger.summary()["remaining"] == nano("0.20")
    now[0] = datetime(2026, 11, 25, 0, 1, tzinfo=zone)
    restarted = UsageLedger(settings, now=lambda: now[0])
    assert restarted.summary()["today"] == 0
    assert restarted.summary()["held"] == nano("0.10")
    assert restarted.summary()["remaining"] == nano("0.40")
    assert restarted.summary()["total"] == nano("0.20")
    with pytest.raises(CostProtectionError, match="interrupted"):
        restarted.reserve("pending", "video", nano("0.10"), pricing(settings))


def test_expensive_or_chunked_analysis_requires_confirmation(settings, transcript, candidate):
    settings.expensive_batch_usd = Decimal("0.001")
    client = Mock()
    client.responses.parse.return_value = response(candidate)
    service = HighlightService(settings, client)
    with pytest.raises(CostProtectionError, match="batch confirmation"):
        service.detect(transcript, SelectionOptions(), allow_api=True)
    client.responses.parse.assert_not_called()
    assert service.detect(transcript, SelectionOptions(), allow_api=True, confirm_batch=True)
    # Cached analysis works with a zero budget, no key and no further consent.
    settings.daily_api_limit_usd = Decimal("0")
    assert service.detect(transcript, SelectionOptions(), allow_api=False)
    assert client.responses.parse.call_count == 1


def test_sensitive_key_is_excluded_from_configuration_and_ledger(settings, candidate, caplog):
    settings.openai_api_key = "secret-test-key-do-not-log"
    assert settings.openai_api_key not in repr(settings)
    assert settings.openai_api_key not in settings.model_dump_json()
    client = Mock()
    client.responses.parse.return_value = response(candidate)
    submit(ProtectedRequests(settings), client)
    assert settings.openai_api_key not in json.dumps(UsageLedger(settings).rows())
    assert settings.openai_api_key not in caplog.text


def test_successful_response_survives_json_cache_write_failure(settings, transcript, candidate, monkeypatch):
    client = Mock()
    client.responses.parse.return_value = response(candidate)
    service = HighlightService(settings, client)
    from auto_clip.services import highlights
    actual_write = highlights.write_json
    monkeypatch.setattr(highlights, "write_json", Mock(side_effect=OSError("disk write failed")))
    with pytest.raises(OSError):
        service.detect(transcript, SelectionOptions(), allow_api=True)
    assert client.responses.parse.call_count == 1
    monkeypatch.setattr(highlights, "write_json", actual_write)
    assert service.detect(transcript, SelectionOptions(), allow_api=False)
    assert client.responses.parse.call_count == 1


def test_quota_exhaustion_does_not_retry(settings):
    error = type("RateLimitError", (Exception,), {})
    failure = error("private response")
    failure.status_code = 429
    failure.body = {"error": {"code": "insufficient_quota"}}
    client = Mock()
    client.responses.parse.side_effect = failure
    with pytest.raises(APIRequestError):
        submit(ProtectedRequests(settings, sleep=lambda seconds: None), client)
    assert client.responses.parse.call_count == 1


def test_real_sdk_retries_are_disabled_and_echoed_key_is_not_logged(settings, caplog):
    import httpx
    import logging
    from openai import OpenAI

    secret = "secret-key-echoed-by-provider"
    requests = []

    def transport(request):
        requests.append(request)
        return httpx.Response(401, json={"error": {"message": "Invalid API key: " + secret,
                              "type": "invalid_request_error", "code": "invalid_api_key"}})

    caplog.set_level(logging.DEBUG)
    with OpenAI(api_key=secret, max_retries=2, http_client=httpx.Client(transport=httpx.MockTransport(transport))) as client:
        with pytest.raises(APIRequestError) as caught:
            submit(ProtectedRequests(settings), client)
    assert len(requests) == 1
    assert secret not in caplog.text and secret not in str(caught.value)
    assert secret not in json.dumps(UsageLedger(settings).rows())
