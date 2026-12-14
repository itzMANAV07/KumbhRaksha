"""
Named simulator scenarios.
Each scenario maps zone_id -> inflow profile callable: (sim_minute) -> people per minute.
Profiles use piecewise ramp-up, plateau, and decay with deterministic seed=42 noise.
Zone IDs MUST match those in data/zones.geojson.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable

InflowFn = Callable[[float], float]

# Deterministic seed source so repeated scenario runs produce identical counts.
_SEED_GEN = random.Random(42)


@dataclass(frozen=True)
class InflowProfile:
    """Piecewise arrival curve (people/min) with ramp-up, plateau, decay, and small noise."""

    base_rate: float
    peak_rate: float
    ramp_end_min: float
    plateau_end_min: float
    decay_end_min: float
    noise_pct: float = 0.04
    seed: int = field(default_factory=lambda: _SEED_GEN.randrange(1, 2**31))

    def __call__(self, sim_minute: float) -> float:
        if sim_minute <= 0:
            rate = self.base_rate
        elif sim_minute < self.ramp_end_min:
            frac = sim_minute / max(self.ramp_end_min, 1e-6)
            rate = self.base_rate + frac * (self.peak_rate - self.base_rate)
        elif sim_minute <= self.plateau_end_min:
            rate = self.peak_rate
        elif sim_minute < self.decay_end_min:
            span = max(self.decay_end_min - self.plateau_end_min, 1e-6)
            frac = (sim_minute - self.plateau_end_min) / span
            rate = self.peak_rate - frac * (self.peak_rate - self.base_rate)
        else:
            rate = self.base_rate

        if self.noise_pct > 0 and rate > 0:
            step = int(round(sim_minute * 1000))
            rng = random.Random(self.seed + step)
            rate *= rng.uniform(1.0 - self.noise_pct, 1.0 + self.noise_pct)
        return max(0.0, rate)


# ── Scenario: calm (idle) ─────────────────────────────────────────────────────
# Gentle arrival rate balanced near ~0.15-0.25 p/m2 equilibrium (always GREEN).

CALM: dict[str, InflowFn] = {
    "har-ki-pauri":     InflowProfile(base_rate=60, peak_rate=95, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
    "brahmakund":       InflowProfile(base_rate=40, peak_rate=65, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
    "ganga-ghat-upper": InflowProfile(base_rate=75, peak_rate=115, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
    "subhash-ghat":     InflowProfile(base_rate=50, peak_rate=80, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
    "moti-bazaar":      InflowProfile(base_rate=100, peak_rate=150, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
    "railway-road":     InflowProfile(base_rate=90, peak_rate=135, ramp_end_min=4, plateau_end_min=14, decay_end_min=26),
}


# ── Scenario: peak_snan_morning ───────────────────────────────────────────────
# Har Ki Pauri main ghat surges past orange while adjacent sectors absorb diverted flow.

PEAK_SNAN_MORNING: dict[str, InflowFn] = {
    "har-ki-pauri":     InflowProfile(base_rate=350, peak_rate=5200, ramp_end_min=4, plateau_end_min=22, decay_end_min=40),
    "ganga-ghat-upper": InflowProfile(base_rate=250, peak_rate=3200, ramp_end_min=5, plateau_end_min=22, decay_end_min=40),
    "subhash-ghat":     InflowProfile(base_rate=220, peak_rate=2400, ramp_end_min=5, plateau_end_min=22, decay_end_min=40),
    "moti-bazaar":      InflowProfile(base_rate=300, peak_rate=3000, ramp_end_min=6, plateau_end_min=22, decay_end_min=40),
    "railway-road":     InflowProfile(base_rate=300, peak_rate=3500, ramp_end_min=5, plateau_end_min=22, decay_end_min=40),
    "brahmakund":       InflowProfile(base_rate=180, peak_rate=2100, ramp_end_min=5, plateau_end_min=22, decay_end_min=40),
}


# ── Scenario: evening_aarti ───────────────────────────────────────────────────
# Focused evening Aarti gathering along Har Ki Pauri and Brahmakund.

EVENING_AARTI: dict[str, InflowFn] = {
    "har-ki-pauri":     InflowProfile(base_rate=300, peak_rate=4200, ramp_end_min=5, plateau_end_min=20, decay_end_min=38),
    "brahmakund":       InflowProfile(base_rate=200, peak_rate=2600, ramp_end_min=5, plateau_end_min=20, decay_end_min=38),
    "ganga-ghat-upper": InflowProfile(base_rate=220, peak_rate=2400, ramp_end_min=6, plateau_end_min=20, decay_end_min=38),
    "subhash-ghat":     InflowProfile(base_rate=180, peak_rate=1800, ramp_end_min=6, plateau_end_min=20, decay_end_min=38),
    "moti-bazaar":      InflowProfile(base_rate=280, peak_rate=2400, ramp_end_min=6, plateau_end_min=20, decay_end_min=38),
    "railway-road":     InflowProfile(base_rate=260, peak_rate=2200, ramp_end_min=6, plateau_end_min=20, decay_end_min=38),
}


# ── Scenario: stampede_risk ───────────────────────────────────────────────────
# Stress test: steep surge saturating toward max_density cap with decay after peak.

STAMPEDE_RISK: dict[str, InflowFn] = {
    "har-ki-pauri":     InflowProfile(base_rate=400, peak_rate=19800, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
    "brahmakund":       InflowProfile(base_rate=300, peak_rate=13200, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
    "ganga-ghat-upper": InflowProfile(base_rate=450, peak_rate=24750, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
    "subhash-ghat":     InflowProfile(base_rate=350, peak_rate=16500, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
    "moti-bazaar":      InflowProfile(base_rate=500, peak_rate=33000, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
    "railway-road":     InflowProfile(base_rate=450, peak_rate=29700, ramp_end_min=2, plateau_end_min=14, decay_end_min=28),
}


# ── Registry ──────────────────────────────────────────────────────────────────

SCENARIOS: dict[str, dict[str, InflowFn]] = {
    "calm":              CALM,
    "peak_snan_morning": PEAK_SNAN_MORNING,
    "evening_aarti":     EVENING_AARTI,
    "stampede_risk":     STAMPEDE_RISK,
}

DEFAULT_SCENARIO = "calm"
