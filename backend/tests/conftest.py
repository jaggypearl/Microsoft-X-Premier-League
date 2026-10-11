"""Shared pytest fixtures.

Generating a match takes a fraction of a second, so a small set of seeded
matches is generated once per test session and shared.
"""

from __future__ import annotations

import pytest

from app.rosters.loader import load_all_rosters
from app.simulator.engine import generate_match

# Fixed seeds keep the suite deterministic (no dependence on wall-clock time).
SAMPLE_SEEDS = list(range(1, 31))


@pytest.fixture(scope="session")
def rosters():
    return load_all_rosters()


@pytest.fixture(scope="session")
def sample_matches(rosters):
    return [generate_match(seed=seed, rosters=rosters) for seed in SAMPLE_SEEDS]


@pytest.fixture(scope="session")
def one_match(rosters):
    return generate_match(seed=2026, home="ARS", away="LIV", rosters=rosters)
