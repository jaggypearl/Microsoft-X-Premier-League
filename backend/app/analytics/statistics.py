"""Counting rules for accepted events; no validation, IO or simulator access."""

from app.analytics.models import MatchAnalyticsSnapshot
from app.models.events import MatchEvent


def percentage(numerator: int, denominator: int) -> float:
    """Percent rounded to two decimals; no attempts means zero success rate."""
    return round(100 * numerator / denominator, 2) if denominator else 0.0


def count_event(snapshot: MatchAnalyticsSnapshot, event: MatchEvent) -> None:
    """Update the private analytics counters from one accepted event."""
    if event.team_id is None:
        return
    team = snapshot.home if event.team_id == snapshot.home.team_id else snapshot.away

    def credit(field: str, player_id: str | None = event.player_id) -> None:
        setattr(team, field, getattr(team, field) + 1)
        if player_id is not None:
            player = snapshot.players[player_id]
            setattr(player, field, getattr(player, field) + 1)

    if event.event_type == "shot":
        credit("shots")
        if event.details.on_target:
            credit("shots_on_target")
        elif event.details.outcome == "missed":
            credit("shots_off_target")
        else:
            credit("shots_blocked")
    elif event.event_type == "goal":
        credit("goals", event.details.scorer_id)
        if event.details.assist_player_id is not None:
            credit("assists", event.details.assist_player_id)
    elif event.event_type == "pass":
        credit("passes_attempted")
        if event.details.outcome == "complete":
            credit("passes_completed")
    elif event.event_type in ("tackle", "foul", "save", "yellow_card"):
        field = {"tackle": "tackles", "foul": "fouls_committed", "save": "saves", "yellow_card": "yellow_cards"}[event.event_type]
        credit(field)
    elif event.event_type == "substitution":
        team.substitutions_made += 1
        snapshot.players[event.details.player_in_id].entered_as_substitute = True
        snapshot.players[event.details.player_out_id].substituted_off = True


def calculate_percentages(snapshot: MatchAnalyticsSnapshot) -> None:
    """Calculate derived fields only when publishing a snapshot."""
    teams = (snapshot.home, snapshot.away)
    total_seconds = sum(team.possession_estimated_seconds for team in teams)
    for team in teams:
        team.shot_conversion_percentage = percentage(team.goals, team.shots)
        team.possession_estimate_percentage = (
            percentage(team.possession_estimated_seconds, total_seconds) if total_seconds else None
        )
    for contribution in (*teams, *snapshot.players.values()):
        contribution.pass_completion_percentage = percentage(contribution.passes_completed, contribution.passes_attempted)
