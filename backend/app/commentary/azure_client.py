"""Azure OpenAI access through the official `openai` SDK."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import asdict, dataclass, field

import openai
from pydantic import Field, ValidationError

from app.commentary.cache import ResponseCache, cache_key
from app.commentary.models import Emotion
from app.commentary.prompts import PROMPT_VERSION
from app.commentary.rate_limit import RateLimiter
from app.commentary.settings import AzureSettings
from app.models.common import StrictModel


def make_client(settings: AzureSettings, timeout: float = 20.0, max_retries: int = 0) -> openai.AsyncOpenAI:
    key = settings.api_key.get_secret_value()
    if settings.api_version:
        return openai.AsyncAzureOpenAI(
            azure_endpoint=settings.endpoint, api_key=key, api_version=settings.api_version,
            timeout=timeout, max_retries=max_retries,
        )
    return openai.AsyncOpenAI(
        base_url=f"{settings.endpoint}/openai/v1/", api_key=key, timeout=timeout, max_retries=max_retries,
    )


def diagnose(error: Exception) -> str:
    """Turn an SDK error into what to fix. Never echoes the raw message (it can contain part of the key)."""
    if isinstance(error, openai.APITimeoutError):
        return "TIMEOUT: no answer in time. Check the network/VPN and try again."
    if isinstance(error, openai.APIConnectionError):
        return "NETWORK: could not reach the endpoint. Check AZURE_OPENAI_ENDPOINT, DNS, proxy and firewall."
    if isinstance(error, openai.APIStatusError):
        code = f"HTTP {error.status_code}, code {error.code or 'n/a'}"
        if error.status_code == 401:
            return f"AUTHENTICATION ({code}): the key is wrong or belongs to another resource. Copy KEY 1 again."
        if error.status_code == 403:
            return f"PERMISSION ({code}): key access or this network is blocked on the resource. Check its networking and access settings."
        if error.status_code == 404:
            return f"DEPLOYMENT ({code}): check AZURE_OPENAI_DEPLOYMENT, the endpoint, and any AZURE_OPENAI_API_VERSION."
        if error.status_code == 429:
            return f"QUOTA / RATE LIMIT ({code}): wait a minute, or raise the deployment's tokens-per-minute limit."
        if error.status_code == 400:
            return f"BAD REQUEST ({code}): the API version or deployed model may not support structured outputs."
        return f"SERVICE ERROR ({code}): retry later and check Azure service health."
    return f"UNEXPECTED RESPONSE ({type(error).__name__}): the reply did not match the requested schema."


class PingReply(StrictModel):
    status: str
    line: str


@dataclass(frozen=True)
class ConnectivityResult:
    model: str
    reply: PingReply
    prompt_tokens: int
    completion_tokens: int
    latency_seconds: float


async def check_connectivity(settings: AzureSettings) -> ConnectivityResult:
    """One small real request, using structured output because commentary generation needs it."""
    async with make_client(settings) as client:
        started = time.perf_counter()
        completion = await client.chat.completions.parse(
            model=settings.deployment, max_completion_tokens=60, response_format=PingReply,
            messages=[{"role": "user", "content": "Set status to 'ok' and line to a five-word football greeting."}],
        )
        latency = time.perf_counter() - started
    reply = completion.choices[0].message.parsed
    if reply is None:
        raise ValueError("no parsed reply")
    usage = completion.usage
    return ConnectivityResult(
        model=completion.model, reply=reply, latency_seconds=latency,
        prompt_tokens=usage.prompt_tokens if usage else 0,
        completion_tokens=usage.completion_tokens if usage else 0,
    )


CHECK_ERRORS = (openai.OpenAIError, ValidationError, ValueError)


# ---------------------------------------------------------------------------
# Commentary generation
# ---------------------------------------------------------------------------


class CommentaryReply(StrictModel):
    """Structured output the model must return."""

    text: str = Field(description="The spoken commentary.")
    emotion: Emotion


@dataclass(frozen=True)
class ModelReply:
    text: str
    emotion: Emotion
    model: str
    cached: bool
    latency_seconds: float


class GenerationError(RuntimeError):
    """No usable reply after the allowed attempts. The message is a safe diagnosis."""


@dataclass
class UsageMetrics:
    requests: int = 0            # HTTP requests sent, retries included
    succeeded: int = 0
    failed: int = 0              # calls that gave up
    retries: int = 0
    rate_limited: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    cached_prompt_tokens: int = 0  # discounted by Azure's automatic prompt caching
    completion_tokens: int = 0
    quota_wait_seconds: float = 0.0  # time spent pacing requests to stay inside the quota
    latencies: list[float] = field(default_factory=list)
    failures: dict[str, int] = field(default_factory=dict)

    def report(self) -> dict:
        data = asdict(self)
        ordered = sorted(data.pop("latencies"))
        if ordered:
            data["latency_median_seconds"] = round(ordered[len(ordered) // 2], 3)
            data["latency_p95_seconds"] = round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 3)
            data["latency_max_seconds"] = round(ordered[-1], 3)
        return data


@dataclass(frozen=True)
class GenerationConfig:
    concurrency: int = 6
    requests_per_minute: int = 10    # starting values; replaced by the limits Azure reports
    tokens_per_minute: int = 10_000
    reserved_share: float = 0.25     # quota kept free for major moments (live play)
    timeout_seconds: float = 15.0
    max_attempts: int = 4
    backoff_base_seconds: float = 1.0
    backoff_cap_seconds: float = 20.0
    temperature: float = 0.9


RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
PERMANENT_STATUS = {401, 403, 404}  # configuration problems: stop sending requests


class AzureGenerator:
    """Structured commentary replies with bounded concurrency, retries, caching and metrics."""

    def __init__(self, settings: AzureSettings, config: GenerationConfig | None = None,
                 cache: ResponseCache | None = None, client=None, sleep=asyncio.sleep):
        self.config = config or GenerationConfig()
        self.metrics = UsageMetrics()
        self.disabled: str | None = None
        self._deployment = settings.deployment
        self._cache = cache or ResponseCache()
        self._client = client or make_client(settings, timeout=self.config.timeout_seconds)
        self._slots = asyncio.Semaphore(self.config.concurrency)
        self._sleep = sleep
        self.limiter = RateLimiter(self.config.requests_per_minute, self.config.tokens_per_minute, self.config.reserved_share, sleep=sleep)
        self._jitter = random.Random()  # retry timing only; never affects content

    async def close(self) -> None:
        await self._client.close()

    async def generate(self, messages: list[dict[str, str]], priority: int = 4, max_tokens: int = 200) -> ModelReply:
        key = cache_key(prompt_version=PROMPT_VERSION, deployment=self._deployment, temperature=self.config.temperature,
                        max_completion_tokens=max_tokens, messages=messages,
                        schema=CommentaryReply.model_json_schema())
        stored = self._cache.get(key)
        if stored is not None:
            try:
                reply = ModelReply(**{**stored, "cached": True})
            except TypeError:
                pass  # entry from an older format
            else:
                self.metrics.cache_hits += 1
                return reply
        if self.disabled:
            raise GenerationError(self.disabled)
        reply = await self._request_with_retries(messages, priority, max_tokens)
        self._cache.put(key, asdict(reply))
        return reply

    async def _request_with_retries(self, messages, priority: int, max_tokens: int) -> ModelReply:
        # Azure counts the prompt plus the reply allowance against the token quota.
        size = sum(len(m["content"]) for m in messages) // 4 + 60 + max_tokens
        for attempt in range(1, self.config.max_attempts + 1):
            if self.disabled:
                raise GenerationError(self.disabled)
            self.metrics.quota_wait_seconds += await self.limiter.acquire(size, priority)
            self.metrics.requests += 1
            try:
                async with self._slots:
                    started = time.perf_counter()
                    reply = await self._request(messages, started, max_tokens)
            except CHECK_ERRORS as error:
                diagnosis = diagnose(error)
                status = getattr(error, "status_code", None)
                if status == 429:
                    self.metrics.rate_limited += 1
                if status in PERMANENT_STATUS:
                    self.disabled = diagnosis
                retryable = status in RETRYABLE_STATUS or status is None
                if not retryable or attempt == self.config.max_attempts:
                    self.metrics.failed += 1
                    label = diagnosis.split(":")[0]
                    self.metrics.failures[label] = self.metrics.failures.get(label, 0) + 1
                    raise GenerationError(diagnosis) from error
                self.metrics.retries += 1
                delay = self._delay(error, attempt)
                if status == 429:
                    self.limiter.block(delay)  # every waiting request must hold back
                else:
                    await self._sleep(delay)
            else:
                self.metrics.succeeded += 1
                self.metrics.latencies.append(reply.latency_seconds)
                return reply
        raise AssertionError("unreachable")

    async def _request(self, messages, started: float, max_tokens: int) -> ModelReply:
        response = await self._client.chat.completions.with_raw_response.parse(
            model=self._deployment, messages=messages, response_format=CommentaryReply,
            temperature=self.config.temperature, max_completion_tokens=max_tokens,
        )
        self.limiter.learn(response.headers)
        completion = response.parse()
        usage = completion.usage
        if usage:
            self.metrics.prompt_tokens += usage.prompt_tokens
            self.metrics.completion_tokens += usage.completion_tokens
            details = getattr(usage, "prompt_tokens_details", None)
            self.metrics.cached_prompt_tokens += (getattr(details, "cached_tokens", 0) or 0) if details else 0
        parsed = completion.choices[0].message.parsed
        if parsed is None or not parsed.text.strip():
            raise ValueError("empty or refused reply")
        return ModelReply(text=" ".join(parsed.text.split()), emotion=parsed.emotion, model=completion.model,
                          cached=False, latency_seconds=time.perf_counter() - started)

    def _delay(self, error: Exception, attempt: int) -> float:
        """Honour Retry-After when Azure sends one; otherwise exponential backoff with jitter."""
        headers = getattr(getattr(error, "response", None), "headers", None) or {}
        try:
            asked = float(headers.get("retry-after", ""))
        except ValueError:
            asked = 0.0
        backoff = self.config.backoff_base_seconds * 2 ** (attempt - 1) * self._jitter.uniform(0.75, 1.25)
        return min(max(asked, backoff), max(self.config.backoff_cap_seconds, min(asked, 60.0)))
