"""Commentary contracts (commentary schema 1.1).

* ``MatchBook``        - who is playing (names only; no results, no added time).
* ``FactSheet``        - everything a passage may claim, known at one instant.
* ``CommentaryMoment`` - a planned passage: when, why, how long, and its facts.
* ``CommentaryLine``   - one finished passage, ready for playback or speech.

Field documentation: docs/DATA_CONTRACTS.md, section "AI commentary".
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.models.common import StrictModel
from app.models.events import Score
from app.state.models import MatchClock

COMMENTARY_SCHEMA_VERSION = "1.1"

Mode = Literal["broadcast", "analyst", "casual"]
MODES: tuple[Mode, ...] = ("broadcast", "analyst", "casual")

MomentKind = Literal[
    "kickoff", "play", "chance", "goal", "goal_reaction", "card", "momentum",
    "probability", "halftime", "second_half_kickoff", "full_time",
]
Emotion = Literal["calm", "building", "excited", "explosive", "reflective"]


class BookPlayer(StrictModel):
    player_id: str
    team_id: str
    name: str = Field(description="Full display name.")
    call_name: str = Field(description="What a commentator says: surname, or the full name when ambiguous.")


class BookTeam(StrictModel):
    team_id: str
    name: str
    short_name: str
    side: Literal["home", "away"]


class MatchBook(StrictModel):
    """Names only. Built from the pre-kickoff state, so it cannot contain a result."""

    match_id: str
    home: BookTeam
    away: BookTeam
    players: dict[str, BookPlayer]

    def team(self, team_id: str) -> BookTeam:
        return self.home if team_id == self.home.team_id else self.away

    def call(self, player_id: str | None) -> str:
        return self.players[player_id].call_name if player_id in self.players else "a player"


class GoalFact(StrictModel):
    team_id: str
    scorer_id: str
    assist_player_id: str | None
    minute: int = Field(description="Football minute (1-based).")
    score_after: Score


class StatValue(StrictModel):
    label: str
    subject_id: str = Field(description="team_id, player_id, or 'passage'.")
    value: float


class Beat(StrictModel):
    """One step of a passage in structured form (used by the fallback writer)."""

    kind: str
    team_id: str | None = None
    player_ids: list[str] = Field(default_factory=list)
    detail: str = ""


class FactSheet(StrictModel):
    """What may be said at one instant. The ``*_lines`` go to the model; the rest is for the verifier."""

    clock: MatchClock
    minute: int = Field(description="Football minute (1-based), e.g. clock 66:12 is the 67th minute.")
    score: Score
    score_before: Score
    # Prompt text, all derived from accepted events and snapshots.
    happening_lines: list[str]
    recent_lines: list[str]
    story_lines: list[str]
    stat_lines: list[str]
    note_lines: list[str] = Field(description="True background about players and teams in this passage.")
    ball_line: str | None = Field(description="Who has the ball when the passage ends.")
    # Structured facts for verification.
    mentionable: list[str] = Field(description="Player IDs the text may name.")
    passage_players: list[str] = Field(description="Players who act in this passage (others are only background).")
    beats: list[Beat]
    turnovers: list[list[str]] = Field(description="[gaining team, losing team] in this passage or on the event just before it.")
    signals: list[str] = Field(description="Things that happened in the passage or just before, e.g. 'interception'.")
    passage_signals: list[str]
    match_signals: list[str] = Field(description="Things that have happened at any time so far.")
    pass_chains: list[list[str]]
    duels: list[list[str]] = Field(description="[winner, loser] pairs: tackles, fouls, saves, blocks.")
    actors: dict[str, list[str]] = Field(description="Signal -> player IDs who did it (passage and just before).")
    goals: list[GoalFact]
    stats: list[StatValue]


class CommentaryMoment(StrictModel):
    moment_id: str
    match_id: str
    mode: Mode
    kind: MomentKind
    priority: int = Field(ge=1, le=4, description="1 = critical ... 4 = routine (same scale as triggers).")
    interrupts: bool = Field(description="May cut off or replace routine commentary that is waiting or playing.")
    clock: MatchClock
    from_sequence: int
    to_sequence: int = Field(description="Nothing after this event influenced the moment.")
    event_ids: list[str]
    focus_event_id: str
    trigger_id: str | None = None
    reason_codes: list[str] = Field(default_factory=list)
    intensity: float = Field(ge=0, le=1)
    target_words: int
    max_words: int
    facts: FactSheet


class SpeechInfo(StrictModel):
    text: str = Field(description="Text with scores and symbols written the way they are spoken.")
    words_per_minute: int
    estimated_seconds: float
    pause_before_seconds: float
    pause_after_seconds: float


class PlayerMention(StrictModel):
    player_id: str
    team_id: str
    name: str = Field(description="As spoken in the text.")


class PlaybackInfo(StrictModel):
    """What a player needs to place a line on the match clock without knowing how it was made."""

    cue_seconds: int = Field(ge=0, description="Seconds since this period kicked off; equals the last covered event's clock.")
    delivery: Literal["pre_generated", "live"]
    interrupts: bool = Field(description="Cut off an interruptible line and discard interruptible lines still waiting.")
    interruptible: bool
    expires_after_seconds: float | None = Field(description="Skip the line if it has not started this long after its cue; null = never skip.")


class VerificationInfo(StrictModel):
    status: Literal["passed", "repaired", "fallback"]
    drafts: int = Field(ge=0, description="Model drafts considered (0 when no reply arrived).")
    findings: list[str] = Field(default_factory=list, description="Checker findings on the drafts, including ones that were fixed.")
    repairs: list[str] = Field(default_factory=list, description="What was removed or added to make a draft true.")
    failure: str | None = Field(default=None, description="Why fallback text was needed.")


class CommentaryLine(StrictModel):
    commentary_schema_version: Literal["1.1"] = COMMENTARY_SCHEMA_VERSION
    commentary_id: str
    match_id: str
    data_origin: Literal["synthetic"] = "synthetic"
    mode: Mode
    order: int = Field(ge=1, description="Playback order within the mode.")
    kind: MomentKind
    priority: int = Field(ge=1, le=4)
    clock: MatchClock
    from_sequence: int
    to_sequence: int
    event_ids: list[str]
    focus_event_id: str = Field(description="The event the line is about (shot, goal, card), else the last one covered.")
    trigger_id: str | None
    team_ids: list[str] = Field(description="Teams the text names.")
    players: list[PlayerMention] = Field(description="Players the text names, in order.")
    score: Score
    text: str
    emotion: Emotion
    speech: SpeechInfo
    playback: PlaybackInfo
    verification: VerificationInfo
    source: Literal["azure", "fallback"]
    cached: bool = False
    model: str | None = None
    prompt_version: str
    latency_seconds: float = Field(ge=0, description="Total time to produce the line, retries included.")


class ScheduledLine(StrictModel):
    """When a line is heard, in seconds since its period kicked off. One voice per mode, so times never overlap."""

    commentary_id: str
    period: Literal[1, 2]
    start_seconds: float
    end_seconds: float
    status: Literal["played", "interrupted", "superseded", "stale"]


class CommentaryTrack(StrictModel):
    mode: Mode
    file: str
    lines: int
    schedule: list[ScheduledLine]


class CommentaryManifest(StrictModel):
    """Entry point for a saved recording (``manifest.json``)."""

    commentary_schema_version: Literal["1.1"] = COMMENTARY_SCHEMA_VERSION
    match_id: str
    data_origin: Literal["synthetic"] = "synthetic"
    delivery: Literal["pre_generated", "live"]
    prompt_version: str
    home: BookTeam
    away: BookTeam
    period_length_seconds: dict[int, int] = Field(description="Actual length of each period including added time.")
    tracks: list[CommentaryTrack]
