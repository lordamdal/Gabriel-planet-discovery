import pytest

from planet_agent.config import SearchConfig
from planet_agent.synthetic import make_lightcurve

# Fast settings: 10-minute cadence, one sector, a short period range.
FAST = dict(offline=True, backend="cpu", max_signals=1, max_period_days=8.0, oversample=3)


@pytest.fixture
def cfg(tmp_path):
    return SearchConfig(home=str(tmp_path / "home"), **FAST)


@pytest.fixture(scope="session")
def planet_lc():
    return make_lightcurve("SYN-P", n_sectors=1, cadence_min=10, noise_ppm=500,
                           planets=[{"period": 2.37, "t0": 2000.8, "duration": 0.11, "depth": 2e-3}],
                           seed=3)


@pytest.fixture(scope="session")
def eb_lc():
    return make_lightcurve("SYN-E", n_sectors=1, cadence_min=10, noise_ppm=500,
                           eclipsing_binary={"period": 1.83, "t0": 2000.5, "duration": 0.12,
                                             "depth_primary": 0.01, "depth_secondary": 0.003},
                           seed=4)
