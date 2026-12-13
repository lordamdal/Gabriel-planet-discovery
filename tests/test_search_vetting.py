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


def _red_noise_lc(eb=None, seed=3):
    """Planet or EB plus correlated (AR(1), ~3 h) noise that the formal errors do not describe."""
    from planet_agent.synthetic import make_lightcurve
    planets = () if eb else ({"period": 3.1, "t0": 2001.0, "duration": 0.1, "depth": 1500e-6},)
    lc = make_lightcurve("SYN-RED", n_sectors=4, noise_ppm=300, variability_ppm=0, planets=planets,
                         eclipsing_binary=eb, seed=seed)
    rng = np.random.default_rng(seed)
    dt = np.diff(lc.time, prepend=lc.time[0])
    phi = np.exp(-dt / 0.12)
    red = np.zeros(len(lc.time))
    for i in range(1, len(red)):
        red[i] = phi[i] * red[i - 1] + np.sqrt(1 - phi[i] ** 2) * rng.normal(0, 250e-6)
    lc.flux = lc.flux + red
    return lc


def test_red_noise_beta():
    from planet_agent.synthetic import make_lightcurve
    from planet_agent.vetting import red_noise_beta
    white = make_lightcurve("SYN-W", n_sectors=2, noise_ppm=500, variability_ppm=0, seed=1)
    assert red_noise_beta(white, 0.1) < 1.2
    assert red_noise_beta(_red_noise_lc(), 0.1, 3.1, 2001.0) > 2.0


def test_secondary_test_robust_to_red_noise_but_catches_eb():
    from planet_agent.vetting import look_elsewhere_threshold, secondary_search
    lc = _red_noise_lc()
    sec = secondary_search(lc, 3.1, 2001.0, 0.1)
    thr = look_elsewhere_threshold(3.0, sec["n_trials"])
    assert sec["empirical_sigma"] > 2 * sec["formal_err_median"]   # formal errors are too small
    assert sec["snr"] < thr                                          # so a planet is not rejected
    eb = _red_noise_lc(eb={"period": 3.1, "t0": 2001.0, "duration": 0.1,
                           "depth_primary": 0.01, "depth_secondary": 0.002})
    sec = secondary_search(eb, 3.1, 2001.0, 0.1)
    assert sec["snr"] > look_elsewhere_threshold(3.0, sec["n_trials"])
    assert abs(sec["phase"] - 0.5) < 0.05


def test_leo_binning():
    from planet_agent.vetting import bin_for_leo
    t = np.arange(0, 10, 2 / 1440)
    f = 1 + np.random.default_rng(0).normal(0, 1e-3, len(t))
    e = np.full_like(t, 1e-3)
    bt, br, bf, be = bin_for_leo(t, f, f, e)
    assert 0.18 < len(bt) / len(t) < 0.22
    assert np.allclose(be, 1e-3 / np.sqrt(5), rtol=0.05)
    assert abs(bf.mean() - f.mean()) < 1e-5


def test_errors_calibrated_to_scatter():
    from planet_agent.detrend import calibrate_errors
    rng = np.random.default_rng(0)
    f = 1 + rng.normal(0, 2e-3, 20000)
    sec = np.repeat([1, 2], 10000)
    e = np.where(sec == 1, 1e-3, 4e-3)          # sector 1 underestimated, sector 2 overestimated
    out, k = calibrate_errors(f, e, sec)
    assert abs(k["1"] - 2.0) < 0.1 and k["2"] == 1.0
    assert np.allclose(out[sec == 2], 4e-3)      # never reduced


def test_parse_tess_eb_tsv():
    from planet_agent.crossmatch import _parse_tess_eb
    txt = ("# source: test\nTIC\tPer\tMorph\tTmag\n \td\t \tmag\n------\t---\t---\t---\n"
           "0300560295\t 20.5887760\t 0.044\t10.776\n0000000042\t\t 0.9\t9.0\n")
    d = _parse_tess_eb(txt)
    assert d[300560295][0]["period"] == 20.588776 and d[42][0]["period"] is None


def test_decimated_periodogram_keeps_peak():
    from planet_agent.search import decimate_spectrum
    p = np.linspace(0.5, 40, 1_000_000)
    pw = np.random.default_rng(0).random(len(p))
    pw[123457] = 50.0
    d = decimate_spectrum({"period": p, "power": pw, "power_detrended": pw})
    assert len(d["period"]) == 20000 and int(d["n_original"]) == len(p)
    assert d["power"].max() == 50.0 and d["period"][d["power"].argmax()] == p[123457]


def test_retry_then_give_up():
    import pytest
    from planet_agent.data import DataUnavailable, _retry
    calls = []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("Request failed")
        return "ok"
    assert _retry(flaky, "x", base_delay=0.0) == "ok" and len(calls) == 3
    with pytest.raises(DataUnavailable):
        _retry(lambda: 1 / 0, "y", attempts=2, base_delay=0.0)


def test_nearby_known_signal_is_a_blend(tmp_path, monkeypatch):
    """A known TOI on a star 1.5' away at the same period makes the signal a blend, not new."""
    from planet_agent import crossmatch as xm
    from planet_agent.pipeline import classify
    def fake_tap(q):
        if "from toi" in q and "between" in q:
            return [{"toi": 336.01, "tid": 55452495, "pl_orbper": 17.7075892, "tfopwg_disp": "FP",
                     "ra": 70.6702790, "dec": -64.8852090}]
        return []
    monkeypatch.setattr(xm, "_tap", fake_tap)
    monkeypatch.setattr(xm, "_http_get", lambda *a, **k: "TIC ID,CTOI,RA,Dec,Period (days)\n")
    r = xm.check_nearby_known(55452503, 70.6351039, -64.9044688, 17.7076, tmp_path)
    assert r["matches"] and abs(r["matches"][0]["sep_arcmin"] - 1.46) < 0.02
    x = {"catalogs": {"nearby_known": r}, "is_known": True}
    assert classify({"verdict": "passes_automated_vetting"}, x) == "astrophysical_false_positive"


def test_cache_key_depends_on_flux_column():
    from planet_agent.data import _cache_key
    a = _cache_key("TIC 1", "TESS", "SPOC", 120, None)
    assert a == "TIC_1_TESS_SPOC_120_all"                     # unchanged for existing caches
    assert _cache_key("TIC 1", "TESS", "SPOC", 120, None, "sap_flux") != a
