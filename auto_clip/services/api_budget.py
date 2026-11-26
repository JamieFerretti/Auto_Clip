"""Small durable spending ledger. All money is stored as integer nanodollars."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, ROUND_CEILING
import json
import logging
import sqlite3
import time
from uuid import uuid4
from zoneinfo import ZoneInfo

from auto_clip.files import cache_key

NANO = 1_000_000_000
# Standard text pricing checked against OpenAI documentation on 2026-11-24.
PRICES = {
    "gpt-4o-mini": ("0.15", "0.075", "0.60"),
    "gpt-4o-mini-2024-07-18": ("0.15", "0.075", "0.60"),
    "gpt-4.1-mini": ("0.40", "0.10", "1.60"),
    "gpt-4.1-mini-2025-04-14": ("0.40", "0.10", "1.60"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS api_usage (
 id TEXT PRIMARY KEY, request_key TEXT NOT NULL, video_id TEXT NOT NULL,
 day TEXT NOT NULL, model TEXT NOT NULL, attempt INTEGER NOT NULL,
 status TEXT NOT NULL, reserved_nano INTEGER NOT NULL, cost_nano INTEGER NOT NULL DEFAULT 0,
 input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER,
 input_rate TEXT NOT NULL, cached_rate TEXT NOT NULL, output_rate TEXT NOT NULL,
 result_json TEXT, error_kind TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS api_usage_day_idx ON api_usage(day);
CREATE INDEX IF NOT EXISTS api_usage_video_idx ON api_usage(video_id);
CREATE INDEX IF NOT EXISTS api_usage_request_idx ON api_usage(request_key);
"""


class CostProtectionError(ValueError):
    pass


class APIRequestError(RuntimeError):
    """Safe public error without the SDK exception/request body attached."""


def silence_sdk_logs():
    # OPENAI_LOG or inherited debug configuration must not dump error bodies,
    # request options or transport exceptions that can echo credentials.
    namespaces = ("openai", "httpx", "httpcore")
    names = set(namespaces) | {name for name in list(logging.Logger.manager.loggerDict)
        if any(name.startswith(prefix + ".") for prefix in namespaces)}
    for name in names:
        logger = logging.getLogger(name)
        logger.setLevel(logging.CRITICAL + 1)
        logger.disabled = True


def nano(usd):
    return int((Decimal(str(usd)) * NANO).to_integral_value(rounding=ROUND_CEILING))


def usd(value):
    return Decimal(value) / NANO


def pricing(settings):
    incoming, outgoing = settings.api_input_usd_per_million, settings.api_output_usd_per_million
    if incoming is not None or outgoing is not None or settings.api_cached_input_usd_per_million is not None:
        if incoming is None or outgoing is None:
            raise CostProtectionError("Set both API_INPUT_USD_PER_MILLION and API_OUTPUT_USD_PER_MILLION for custom pricing")
        cached = settings.api_cached_input_usd_per_million
        return incoming, incoming if cached is None else cached, outgoing
    if settings.openai_model not in PRICES:
        raise CostProtectionError("Unknown model pricing. Configure API_INPUT_USD_PER_MILLION and API_OUTPUT_USD_PER_MILLION before paid analysis")
    return tuple(Decimal(value) for value in PRICES[settings.openai_model])


def settings_for_model(settings, model=None):
    if model is None or model == settings.openai_model:
        return settings
    # A custom rate for one model must never be silently reused for another.
    return settings.model_copy(update={"openai_model": model,
        "api_input_usd_per_million": None, "api_cached_input_usd_per_million": None,
        "api_output_usd_per_million": None})


def token_cost(input_tokens, cached_tokens, output_tokens, rates):
    incoming, cached, outgoing = rates
    return nano(((input_tokens-cached_tokens)*incoming + cached_tokens*cached + output_tokens*outgoing) / 1_000_000)


def request_bound(instructions, text, schema, max_output_tokens, rates):
    # UTF-8 byte count is intentionally more conservative than words/4. Include
    # the complete structured-output schema and a message/serialization allowance.
    input_bound = len((instructions + text + json.dumps(schema, ensure_ascii=False)).encode("utf-8")) + 1024
    return token_cost(input_bound, 0, max_output_tokens, (max(rates[0], rates[1]), rates[1], rates[2]))


def request_identity(settings, instructions, text, schema):
    return cache_key([settings.openai_model, instructions, text, schema, settings.max_output_tokens])


class UsageLedger:
    def __init__(self, settings, now=None):
        self.settings = settings
        self.path = settings.data_dir / "auto_clip.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.zone = ZoneInfo(settings.api_budget_timezone)
        self.now = now or (lambda: datetime.now(self.zone))
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.row_factory = sqlite3.Row
            yield db

    def day(self):
        return self.now().astimezone(self.zone).date().isoformat()

    def limits(self, db):
        """Honor lowered UI limits even in an already running worker/session."""
        limit, attempts = self.settings.daily_api_limit_usd, self.settings.api_retry_attempts
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_preferences'").fetchone():
            row = db.execute("SELECT value FROM app_preferences WHERE key='technical_settings'").fetchone()
            if row:
                try:
                    values = json.loads(row[0])
                    saved_limit = Decimal(str(values.get("daily_api_limit_usd", limit)))
                    saved_attempts = values.get("api_retry_attempts", attempts)
                    if not saved_limit.is_finite() or saved_limit < 0 or type(saved_attempts) is not int or not 1 <= saved_attempts <= 3:
                        raise ValueError()
                    limit, attempts = min(limit, saved_limit), min(attempts, saved_attempts)
                except (ValueError, TypeError, ArithmeticError, AttributeError):
                    raise CostProtectionError("Invalid saved spending limits. No request submitted") from None
        return limit, attempts

    def rows(self, video_id=None):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT id,request_key,video_id,day,model,attempt,status,reserved_nano,cost_nano,
                input_tokens,cached_input_tokens,output_tokens,input_rate,cached_rate,output_rate,error_kind,created_at
                FROM api_usage WHERE (? IS NULL OR video_id=?) ORDER BY created_at DESC, rowid DESC""",
                (video_id, video_id))]

    def summary(self, video_id=None):
        with self.connect() as db:
            row = db.execute("""SELECT COALESCE(SUM(CASE WHEN day=? THEN cost_nano ELSE 0 END),0) AS today,
                COALESCE(SUM(CASE WHEN status='pending' THEN reserved_nano ELSE 0 END),0) AS held,
                COALESCE(SUM(cost_nano),0) AS total,
                COALESCE(SUM(input_tokens),0) AS input_tokens,
                COALESCE(SUM(cached_input_tokens),0) AS cached_input_tokens,
                COALESCE(SUM(output_tokens),0) AS output_tokens,
                COUNT(*) AS requests FROM api_usage WHERE (? IS NULL OR video_id=?)""",
                (self.day(), video_id, video_id)).fetchone()
            result = dict(row)
            charged, held = result["today"], result["held"]
            if video_id is not None:
                charged = db.execute("SELECT COALESCE(SUM(cost_nano),0) FROM api_usage WHERE day=?", (self.day(),)).fetchone()[0]
                held = db.execute("SELECT COALESCE(SUM(reserved_nano),0) FROM api_usage WHERE status='pending'").fetchone()[0]
            result["remaining"] = max(0, nano(self.limits(db)[0]) - charged - held)
            return result

    def cached(self, request_key):
        with self.connect() as db:
            row = db.execute("SELECT result_json FROM api_usage WHERE request_key=? AND status='complete' AND result_json IS NOT NULL LIMIT 1",
                             (request_key,)).fetchone()
            return json.loads(row[0]) if row else None

    def reserve(self, request_key, video_id, amount, rates):
        with self.connect() as db:
            # Serializes budget checks and duplicate checks across processes/sessions.
            db.execute("BEGIN IMMEDIATE")
            day = self.day()
            rows = db.execute("SELECT status,result_json FROM api_usage WHERE request_key=?", (request_key,)).fetchall()
            for row in rows:
                if row["status"] == "complete" and row["result_json"]:
                    return None, json.loads(row["result_json"])
            if any(row["status"] == "pending" for row in rows):
                raise CostProtectionError("Identical analysis is in progress or was interrupted. Its budget reservation is retained to prevent duplicate charges")
            if any(row["status"] == "invalid" for row in rows):
                raise CostProtectionError("This request already returned unusable analysis. Cached billing is retained; change analysis settings before submitting another paid request")
            limit, attempts = self.limits(db)
            if len(rows) >= attempts:
                raise CostProtectionError("Three-attempt protection reached for this request (or a lower configured cap). No more identical API requests will be submitted")
            charged = db.execute("SELECT COALESCE(SUM(cost_nano),0) FROM api_usage WHERE day=?", (day,)).fetchone()[0]
            held = db.execute("SELECT COALESCE(SUM(reserved_nano),0) FROM api_usage WHERE status='pending'").fetchone()[0]
            if limit <= 0 or charged + held + amount > nano(limit):
                raise CostProtectionError(f"Daily API limit (${limit} USD) would be exceeded. No request submitted")
            request_id = uuid4().hex
            db.execute("""INSERT INTO api_usage(id,request_key,video_id,day,model,attempt,status,reserved_nano,input_rate,cached_rate,output_rate)
                VALUES(?,?,?,?,?,?,'pending',?,?,?,?)""", (request_id, request_key, video_id, day,
                self.settings.openai_model, len(rows)+1, amount, *(str(rate) for rate in rates)))
            return request_id, None

    def finish(self, request_id, status, usage=None, result=None, error_kind=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM api_usage WHERE id=?", (request_id,)).fetchone()
            if row is None or row["status"] != "pending":
                raise CostProtectionError("API ledger entry is not pending; refusing to change billing")
            tokens = None
            if usage is not None:
                incoming = getattr(usage, "input_tokens", None)
                outgoing = getattr(usage, "output_tokens", None)
                detail = getattr(usage, "input_tokens_details", None)
                cached = getattr(detail, "cached_tokens", 0) if detail else 0
                if (type(incoming) is int and type(outgoing) is int and type(cached) is int
                        and 0 <= cached <= incoming and outgoing >= 0):
                    tokens = incoming, cached, outgoing
            cost = row["reserved_nano"]
            if tokens is not None:
                rates = tuple(Decimal(row[key]) for key in ("input_rate", "cached_rate", "output_rate"))
                cost = token_cost(*tokens, rates)
            elif status == "rejected":
                cost = 0
            db.execute("""UPDATE api_usage SET status=?,cost_nano=?,input_tokens=?,cached_input_tokens=?,output_tokens=?,result_json=?,error_kind=? WHERE id=?""",
                (status, cost, *(tokens or (None, None, None)), json.dumps(result) if result is not None else None,
                 error_kind, request_id))


class ProtectedRequests:
    def __init__(self, settings, ledger=None, sleep=time.sleep):
        self.settings = settings
        self.ledger = ledger or UsageLedger(settings)
        self.sleep = sleep
        self.sent = 0
        self.request_ids = []

    def submit(self, client, video_id, instructions, text, schema, parse_type):
        settings = self.settings
        from openai import OpenAI
        silence_sdk_logs()
        if isinstance(client, OpenAI):
            client = client.with_options(max_retries=0)
        key = request_identity(settings, instructions, text, schema)
        cached = self.ledger.cached(key)
        if cached is not None:
            return parse_type.model_validate(cached)
        rates = pricing(settings)
        bound = request_bound(instructions, text, schema, settings.max_output_tokens, rates)
        for attempt in range(settings.api_retry_attempts):
            if self.sent >= settings.max_api_requests:
                raise CostProtectionError("MAX_API_REQUESTS reached, including retry attempts. Completed results are preserved")
            request_id, cached = self.ledger.reserve(key, video_id, bound, rates)
            if cached is not None:
                return parse_type.model_validate(cached)
            self.sent += 1
            self.request_ids.append(request_id)
            try:
                response = client.responses.parse(model=settings.openai_model, instructions=instructions, input=text,
                    text_format=parse_type, max_output_tokens=settings.max_output_tokens, store=False,
                    service_tier="default")
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                status = status if type(status) is int else None
                name = type(exc).__name__
                body = getattr(exc, "body", {})
                code = body.get("code") if isinstance(body, dict) else None
                if isinstance(body, dict) and isinstance(body.get("error"), dict):
                    code = body["error"].get("code", code)
                rejected = status is not None and 400 <= status < 500 and status not in (408, 409)
                self.ledger.finish(request_id, "rejected" if rejected else "uncertain", error_kind=name)
                retry = code != "insufficient_quota" and (status in (408, 409, 429) or (status is not None and status >= 500)
                    or name in ("APIConnectionError", "APITimeoutError"))
                if retry and attempt+1 < settings.api_retry_attempts:
                    self.sleep(min(2**attempt, 4))
                    continue
                raise APIRequestError("OpenAI request failed. Check key, billing, model access and connectivity. Retry attempts and any uncertain charges were recorded") from None
            try:
                parsed = response.output_parsed
                if parsed is None:
                    raise ValueError("AI analysis was refused or incomplete")
                result = parse_type.model_validate(parsed)
            except (ValueError, TypeError, AttributeError):
                self.ledger.finish(request_id, "invalid", getattr(response, "usage", None), error_kind="invalid_output")
                raise CostProtectionError("AI analysis was refused, incomplete or invalid. Its usage was recorded; no automatic retry") from None
            # Commit billing and the validated response atomically before file-cache writes.
            self.ledger.finish(request_id, "complete", getattr(response, "usage", None), result.model_dump())
            return result
        raise CostProtectionError("API attempt limit reached")
