"""Default settings. Every value here is recorded in each run's manifest."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def default_home() -> Path:
    return Path(os.environ.get("PLANET_AGENT_HOME", Path.cwd() / "planet-agent-data"))


@dataclass
class SearchConfig:
    # Data
    mission: str = "TESS"
    author: str = "SPOC"          # SPOC 2-min light curves by default; "QLP" or "TESS-SPOC" for FFIs
    exptime: int | None = 120
    flux_column: str = "pdcsap_flux"
    # Detrending
    detrend_method: str = "biweight"
    detrend_window_days: float = 0.75
    sigma_clip_upper: float = 4.0
    # Search
    search_method: str = "bls"     # "bls" or "tls"
    backend: str = "auto"          # "auto", "cpu", "gpu"
    min_period_days: float = 0.5
    max_period_days: float | None = None   # None: half the baseline, capped at 40 d
    durations_hours: tuple[float, ...] = (0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)
    oversample: int = 5
    max_signals: int = 3
    # 'all' keeps every periodogram and plot; 'flagged' deletes them for plain false alarms
    # (and periodograms of below-threshold or duplicate signals) once classified, to save disk.
    keep_artifacts: str = "all"
    # Detection and vetting thresholds
    min_sde: float = 9.0
    min_snr: float = 7.1
    min_transits: int = 3
    odd_even_sigma: float = 3.0
    secondary_sigma: float = 3.0
    max_radius_rjup: float = 2.0
    # Reproducibility
    seed: int = 12345
    offline: bool = False
    home: str = field(default_factory=lambda: str(default_home()))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["durations_hours"] = list(self.durations_hours)
        return d

    @property
    def cache_dir(self) -> Path:
        # PLANET_AGENT_CACHE puts downloads elsewhere, e.g. node-local disk in Slurm jobs,
        # while runs (results) stay under home.
        p = Path(os.environ.get("PLANET_AGENT_CACHE") or Path(self.home) / "cache")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def runs_dir(self) -> Path:
        p = Path(self.home) / "runs"
        p.mkdir(parents=True, exist_ok=True)
        return p


DEFAULT_MODEL = os.environ.get("PLANET_AGENT_MODEL", "claude-opus-5-5")
