import numpy as np

from planet_agent.bls import bls_binned, frequency_grid
from planet_agent.crossmatch import period_match
from planet_agent.detrend import clean, flatten
from planet_agent.search import search_once
from planet_agent.vetting import vet_signal


def _prep(lc):
    c, _ = clean(lc)
    f, _, _ = flatten(c, 0.75)
    return c, f


def test_recovers_injected_planet(planet_lc, cfg):
    _, flat = _prep(planet_lc)
    s = search_once(flat, min_period=0.5, max_period=8, durations_hours=(1.5, 2.5, 4), oversample=3)
    assert period_match(s["period"], 2.37, 0.005) == 1.0
    assert s["sde"] > cfg.min_sde and s["snr"] > 10


def test_planet_passes_vetting(planet_lc, cfg):
    raw, flat = _prep(planet_lc)
    s = search_once(flat, min_period=0.5, max_period=8, durations_hours=(1.5, 2.5, 4), oversample=3)
    s["id"] = "s1"
    v = vet_signal(raw, flat, s, {"Teff": 5772, "rad": 1, "mass": 1, "logg": 4.44, "rho": 1.0,
                                  "e_Teff": 100, "e_rad": 0.1, "e_mass": 0.1, "tic": None}, cfg,
                   use_leo=False)
    assert v["verdict"] == "passes_automated_vetting", v["failed_false_positive_tests"]


def test_eclipsing_binary_rejected(eb_lc, cfg):
    raw, flat = _prep(eb_lc)
    s = search_once(flat, min_period=0.5, max_period=8, durations_hours=(1.5, 2.5, 4), oversample=3)
    s["id"] = "s1"
    v = vet_signal(raw, flat, s, {"Teff": 5772, "rad": 1, "mass": 1, "logg": 4.44, "rho": 1.0,
                                  "e_Teff": 100, "e_rad": 0.1, "e_mass": 0.1, "tic": None}, cfg,
                   use_leo=False)
    assert v["verdict"] == "likely_astrophysical_false_positive"


def test_numpy_bls_agrees_with_astropy(planet_lc):
    _, flat = _prep(planet_lc)
    periods = frequency_grid(flat.baseline, 1.5, 4.0, 0.05, 3)      # returns periods in days
    r = bls_binned(flat.time, flat.flux, flat.flux_err, periods, np.array([0.08, 0.12]), backend="cpu")
    best = r["period"][np.argmax(r["power"])]
    assert period_match(best, 2.37, 0.005) == 1.0


def test_period_harmonics():
    assert period_match(4.74, 2.37) == 2.0
    assert period_match(1.185, 2.37) == 0.5
    assert period_match(3.1, 2.37) is None
    assert period_match(2.0, None) is None
