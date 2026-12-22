"""Speech-ready text and pacing, plus an optional Azure Speech adapter.

The text engine never needs a speech resource. The adapter uses Microsoft's
standard prebuilt neural voices; it does not clone or imitate any real person.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import httpx
from pydantic import SecretStr

from app.commentary.models import CommentaryLine, Emotion, MomentKind, SpeechInfo
from app.commentary.settings import ENV_FILE, SettingsError, read_env_file
from app.paths import COMMENTARY_DIR

SPOKEN = ["nil", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
WORDS_PER_MINUTE: dict[Emotion, int] = {"calm": 150, "building": 165, "excited": 185, "explosive": 190, "reflective": 145}
PAUSE_AFTER: dict[MomentKind, float] = {"goal": 1.5, "halftime": 2.0, "full_time": 2.0, "chance": 0.8}


def spoken_text(text: str) -> str:
    """'2-0' -> 'two nil', '1-1' -> 'one all', '55%' -> '55 percent', 'xG' -> 'expected goals'."""
    def score(match: re.Match) -> str:
        first, second = int(match[1]), int(match[2])
        if first >= len(SPOKEN) or second >= len(SPOKEN):
            return match[0]
        return f"{SPOKEN[first]} {'all' if first == second and first else SPOKEN[second]}"

    text = re.sub(r"(?<![\d-])(\d{1,2})[-–](\d{1,2})(?![\d-])", score, text)
    text = re.sub(r"\s?%", " percent", text)
    text = re.sub(r"\bxG\b", "expected goals", text)
    return " ".join(text.replace("—", ", ").replace(" ,", ",").split())


def speech_info(text: str, emotion: Emotion, kind: MomentKind) -> SpeechInfo:
    spoken = spoken_text(text)
    rate = WORDS_PER_MINUTE[emotion]
    pauses = 0.25 * len(re.findall(r"[.!?…]", spoken))
    return SpeechInfo(
        text=spoken, words_per_minute=rate, estimated_seconds=round(len(spoken.split()) / rate * 60 + pauses, 2),
        pause_before_seconds=0.0 if kind in ("goal", "chance") else 0.4, pause_after_seconds=PAUSE_AFTER.get(kind, 0.5),
    )


# --- optional Azure Speech adapter ------------------------------------------------


@dataclass(frozen=True)
class SpeechSettings:
    region: str
    api_key: SecretStr
    voice: str = "en-GB-RyanNeural"


def load_speech_settings(environ: Mapping[str, str] | None = None, env_file: Path = ENV_FILE) -> SpeechSettings:
    environ = os.environ if environ is None else environ
    from_file = read_env_file(env_file)

    def get(name: str) -> str:
        return (environ.get(name) or from_file.get(name) or "").strip()

    if not get("AZURE_SPEECH_KEY") or not re.fullmatch(r"[a-z0-9]+", get("AZURE_SPEECH_REGION")):
        raise SettingsError("speech is optional and not configured: set AZURE_SPEECH_KEY and AZURE_SPEECH_REGION (e.g. uksouth)")
    return SpeechSettings(region=get("AZURE_SPEECH_REGION"), api_key=SecretStr(get("AZURE_SPEECH_KEY")),
                          voice=get("AZURE_SPEECH_VOICE") or SpeechSettings.voice)


PROSODY: dict[Emotion, tuple[str, str]] = {  # rate, pitch
    "calm": ("0%", "0%"), "building": ("+6%", "+2%"), "excited": ("+14%", "+6%"), "explosive": ("+18%", "+12%"), "reflective": ("-4%", "-2%"),
}


def to_ssml(line: CommentaryLine, voice: str) -> str:
    rate, pitch = PROSODY[line.emotion]
    pause = round(line.speech.pause_after_seconds * 1000)
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-GB">'
            f"<voice name={quoteattr(voice)}><prosody rate={quoteattr(rate)} pitch={quoteattr(pitch)}>{escape(line.speech.text)}</prosody>"
            f'<break time="{pause}ms"/></voice></speak>')


class AzureSpeech:
    """Azure Speech REST text-to-speech with an on-disk audio cache."""

    FORMAT = "audio-24khz-96kbitrate-mono-mp3"

    def __init__(self, settings: SpeechSettings, cache_dir: Path = COMMENTARY_DIR / "audio", transport: httpx.BaseTransport | None = None):
        self._settings, self._cache_dir = settings, cache_dir
        self._client = httpx.Client(timeout=30.0, transport=transport)

    def synthesize(self, line: CommentaryLine) -> Path:
        ssml = to_ssml(line, self._settings.voice)
        path = self._cache_dir / f"{hashlib.sha256((self.FORMAT + ssml).encode()).hexdigest()}.mp3"
        if path.exists():
            return path
        response = self._client.post(
            f"https://{self._settings.region}.tts.speech.microsoft.com/cognitiveservices/v1", content=ssml.encode("utf-8"),
            headers={"Ocp-Apim-Subscription-Key": self._settings.api_key.get_secret_value(), "Content-Type": "application/ssml+xml",
                     "X-Microsoft-OutputFormat": self.FORMAT, "User-Agent": "commentary-tts"},
        )
        if response.status_code != 200:
            raise RuntimeError(f"Azure Speech returned HTTP {response.status_code}")
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(response.content)
        os.replace(temporary, path)
        return path
