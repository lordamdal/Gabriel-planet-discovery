"""Offline demo targets: synthetic light curves with known answers.

They exist so a new user can check the whole chain works in a minute, with no
network. They are labelled synthetic everywhere and can never be reported as a
new candidate.
"""

from __future__ import annotations

from .synthetic import make_lightcurve


def demo_targets(seed: int = 7) -> dict:
    planet = make_lightcurve("SYN-PLANET", n_sectors=2, noise_ppm=700,
                             planets=[{"period": 3.71, "t0": 2001.3, "duration": 0.12, "depth": 1.4e-3}],
                             seed=seed)
    planet.meta["simulated_catalog"] = [{"name": "SYN-PLANET b (simulated)", "period": 3.71}]
    planet.meta["truth"] = {"kind": "planet", "period": 3.71}
    eb = make_lightcurve("SYN-EB", n_sectors=2, noise_ppm=700,
                         eclipsing_binary={"period": 2.43, "t0": 2000.9, "duration": 0.14,
                                           "depth_primary": 0.012, "depth_secondary": 0.004},
                         seed=seed + 1)
    eb.meta["truth"] = {"kind": "eclipsing_binary", "period": 2.43}
    quiet = make_lightcurve("SYN-QUIET", n_sectors=2, noise_ppm=700, seed=seed + 2)
    quiet.meta["truth"] = {"kind": "no_signal"}
    return {lc.target: lc for lc in (planet, eb, quiet)}
