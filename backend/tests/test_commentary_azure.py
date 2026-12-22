"""Azure settings, requests, retries, caching, quota pacing and speech adapter. No network access."""

import asyncio
import json

import httpx
import openai
import pytest

from app.commentary.azure_client import AzureGenerator, GenerationConfig, GenerationError, diagnose, make_client
from app.commentary.cache import ResponseCache
from app.commentary.rate_limit import RateLimiter
from app.commentary.settings import SettingsError, load_settings

SECRET = "not-a-real-key-123"
ENV = {
    "AZURE_OPENAI_ENDPOINT": "https://example.openai.azure.com/openai/v1/",
    "AZURE_OPENAI_API_KEY": SECRET, "AZURE_OPENAI_DEPLOYMENT": "demo",
}


def test_environment_overrides_file_and_key_is_masked(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text('# note\nAZURE_OPENAI_DEPLOYMENT="from-file"\nAZURE_OPENAI_API_VERSION=2024-10-21\n', encoding="utf-8")
    settings = load_settings(ENV, env_file)
    assert (settings.endpoint, settings.deployment) == ("https://example.openai.azure.com", "demo")
    assert settings.api_version == "2024-10-21"
    assert SECRET not in repr(settings) + str(settings) + settings.model_dump_json()


def test_file_fallback_and_missing_key(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("AZURE_OPENAI_DEPLOYMENT='from-file'\nAZURE_OPENAI_API_KEY=\n", encoding="utf-8")
    partial = {"AZURE_OPENAI_ENDPOINT": ENV["AZURE_OPENAI_ENDPOINT"]}
    with pytest.raises(SettingsError, match="missing AZURE_OPENAI_API_KEY:"):
        load_settings(partial, env_file)
    assert load_settings({**partial, "AZURE_OPENAI_API_KEY": SECRET}, env_file).deployment == "from-file"


def test_bad_endpoint_error_does_not_leak_key(tmp_path):
    with pytest.raises(SettingsError) as caught:
        load_settings({**ENV, "AZURE_OPENAI_ENDPOINT": "example"}, tmp_path / "none")
    assert SECRET not in str(caught.value)


def test_client_uses_v1_route(tmp_path):
    client = make_client(load_settings(ENV, tmp_path / "none"))
    assert str(client.base_url) == "https://example.openai.azure.com/openai/v1/"
    asyncio.run(client.close())


@pytest.mark.parametrize("status, label", [
    (400, "BAD REQUEST"), (401, "AUTHENTICATION"), (403, "PERMISSION"),
    (404, "DEPLOYMENT"), (429, "QUOTA"), (503, "SERVICE ERROR"),
])
def test_diagnosis_names_the_problem_without_echoing_the_message(status, label):
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.test"))
    text = diagnose(openai.APIStatusError(f"bad key {SECRET}", response=response, body=None))
    assert text.startswith(label) and SECRET not in text


# --- generator: the real SDK against a fake HTTP server -------------------------------

MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def ok(text="Here we go.", emotion="calm", raw=None):
    body = {"id": "1", "object": "chat.completion", "created": 1, "model": "gpt-test", "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": raw or json.dumps({"text": text, "emotion": emotion})}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110, "prompt_tokens_details": {"cached_tokens": 40}}}
    return httpx.Response(200, json=body, headers={"x-ratelimit-limit-requests": "77", "x-ratelimit-limit-tokens": "88000"})


def error(status, **headers):
    return httpx.Response(status, json={"error": {"code": "x", "message": SECRET}}, headers=headers)


class FakeAzure:
    def __init__(self, tmp_path, responses, **config):
        self.responses, self.requests, self.sleeps, self.now = list(responses), [], [], 0.0
        settings = load_settings(ENV, tmp_path / "none")
        client = openai.AsyncOpenAI(base_url=f"{settings.endpoint}/openai/v1/", api_key=SECRET, max_retries=0,
                                    http_client=httpx.AsyncClient(transport=httpx.MockTransport(self.handle)))
        self.generator = AzureGenerator(settings, GenerationConfig(**config), ResponseCache(tmp_path / "cache"), client, self.sleep)
        self.generator.limiter = RateLimiter(100, 1_000_000, clock=lambda: self.now, sleep=self.sleep)

    def handle(self, request):
        self.requests.append(json.loads(request.content))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def call(self, **options):
        return asyncio.run(self.generator.generate(MESSAGES, **options))


def test_reply_is_parsed_measured_and_cached(tmp_path):
    azure = FakeAzure(tmp_path, [ok()])
    first, second = azure.call(max_tokens=99), azure.call(max_tokens=99)
    assert (first.text, first.cached, second.text, second.cached) == ("Here we go.", False, "Here we go.", True)
    assert len(azure.requests) == 1 and azure.requests[0]["max_completion_tokens"] == 99
    assert azure.requests[0]["response_format"]["type"] == "json_schema"
    metrics = azure.generator.metrics
    assert (metrics.prompt_tokens, metrics.cached_prompt_tokens, metrics.completion_tokens, metrics.cache_hits) == (100, 40, 10, 1)
    assert azure.generator.limiter.requests_per_minute == 77 and azure.generator.limiter.tokens_per_minute == 88000
    assert SECRET not in "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "cache").rglob("*.json"))


def test_damaged_cache_entry_is_ignored(tmp_path):
    azure = FakeAzure(tmp_path, [ok(), ok("Again.")])
    azure.call()
    next((tmp_path / "cache").rglob("*.json")).write_text("{broken", encoding="utf-8")
    assert azure.call().text == "Again."


def test_rate_limit_waits_as_long_as_azure_asks(tmp_path):
    azure = FakeAzure(tmp_path, [error(429, **{"retry-after": "7"}), ok()])
    assert azure.call().text == "Here we go."
    assert sum(azure.sleeps) >= 7
    assert (azure.generator.metrics.rate_limited, azure.generator.metrics.retries) == (1, 1)


@pytest.mark.parametrize("problem", [error(503), httpx.ReadTimeout("slow"), httpx.ConnectError("down"), ok(raw='{"text": 1}')])
def test_temporary_problems_are_retried(tmp_path, problem):
    azure = FakeAzure(tmp_path, [problem, ok()])
    assert azure.call().text == "Here we go."
    assert azure.sleeps


def test_retries_are_bounded_and_back_off(tmp_path):
    azure = FakeAzure(tmp_path, [error(500) for _ in range(3)], max_attempts=3)
    with pytest.raises(GenerationError, match="SERVICE ERROR") as caught:
        azure.call()
    assert len(azure.requests) == 3 and azure.sleeps[1] > azure.sleeps[0]
    assert SECRET not in str(caught.value)


def test_wrong_key_stops_all_further_requests(tmp_path):
    azure = FakeAzure(tmp_path, [error(401)])
    for _ in range(3):
        with pytest.raises(GenerationError, match="AUTHENTICATION"):
            azure.call()
    assert len(azure.requests) == 1


# --- quota pacing ----------------------------------------------------------------------


def paced(requests, tokens, jobs):
    """Run (priority, tokens) jobs through a limiter on a fake clock; returns (time, priority) in sending order."""
    now, sent = [0.0], []

    async def sleep(seconds):
        now[0] += seconds / max(1, len(jobs))
        await asyncio.sleep(0)

    async def scenario():
        limiter = RateLimiter(requests, tokens, clock=lambda: now[0], sleep=sleep)

        async def job(priority, size):
            await limiter.acquire(size, priority)
            sent.append((now[0], priority))
        await asyncio.gather(*(job(*j) for j in jobs))

    asyncio.run(scenario())
    return sent


def test_quota_is_respected_and_headroom_is_kept_for_goals():
    sent = paced(4, 10_000, [(4, 100)] * 5 + [(1, 100)])
    first_minute = [priority for when, priority in sent if when < 60]
    assert first_minute.count(4) == 3 and first_minute.count(1) == 1
    assert len(sent) == 6


def test_token_quota_delays_requests():
    sent = paced(100, 1000, [(1, 600), (1, 600)])
    assert sent[1][0] >= 60


# --- optional speech adapter --------------------------------------------------------------


def test_speech_adapter_posts_ssml_once_and_caches(tmp_path, one_match):
    from pydantic import SecretStr

    from app.commentary.pipeline import plan_match, render
    from app.commentary.speech import AzureSpeech, SpeechSettings
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, content=b"mp3")

    line = asyncio.run(render(plan_match(one_match.metadata, list(one_match.events[:1]), ("broadcast",)), None))["broadcast"][0]
    speech = AzureSpeech(SpeechSettings("uksouth", SecretStr(SECRET)), tmp_path, httpx.MockTransport(handle))
    assert speech.synthesize(line) == speech.synthesize(line)
    assert len(calls) == 1 and calls[0].url.host == "uksouth.tts.speech.microsoft.com" and b"<speak" in calls[0].content
