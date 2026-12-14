"""Find new data: TESS sectors a star has that a run did not use, and new stars to search.

Sectors. MAST's TESSCut service lists every full-frame-image (FFI) sector that covers a sky
position, as soon as the sector is released. Comparing that list with the sectors a run used
(its data provenance) gives the new sectors. For each new sector the official light curve is
used when it exists (SPOC 2-min, TESS-SPOC FFI); otherwise a simple-aperture light curve is
made from a TESSCut cutout, so stars without official light curves in a sector are not lost.

Ephemeris check. For a signal with a period, a reference time and a duration, the new sectors
alone (data never used to find the signal) are folded at the predicted transit times. The dip
measured there is compared with the depth found before, with the scatter of the same
measurement at random phases, and with nearby times (a timing scan). This is a consistency
check on new data, not a confirmation: TESS-only data cannot rule out blends.

Targets. The repo's list builders are run with the usual exclusions (TOIs, CTOIs, known hosts)
and every star already searched in any run is removed, so a new list never repeats work.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .data import DataUnavailable, LightCurveData, _spoc_direct, _tess_spoc_direct, canonical_target
from .provenance import to_jsonable

TESSCUT_SECTORS = "https://mast.stsci.edu/tesscut/api/v0.1/sector?ra={ra}&dec={dec}&radius=0m"
REPO = Path(__file__).resolve().parents[2]
MAX_POINT_SCATTER = 0.05     # 5% per point: far noisier than any usable TESS light curve of these stars


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ffi_sectors(ra: float, dec: float, attempts: int = 4) -> list[int]:
    """Every released FFI sector covering (ra, dec), from MAST TESSCut."""
    import requests
    last = None
    for i in range(attempts):
        try:
            r = requests.get(TESSCUT_SECTORS.format(ra=ra, dec=dec), timeout=60)
            r.raise_for_status()
            return sorted({int(x["sector"]) for x in r.json().get("results", [])})
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (i + 1))
    raise DataUnavailable(f"TESSCut sector list failed for {ra:.5f} {dec:.5f}: {last}")


def searched_targets(runs_dir: Path) -> set[str]:
    """Every target any run attempted (from summary.json files)."""
    out = set()
    for s in Path(runs_dir).glob("*/summary.json"):
        try:
            for r in json.loads(s.read_text()).get("results", []):
                if r.get("target"):
                    out.add(canonical_target(r["target"]))
        except (OSError, ValueError):
            continue
    return out


# ---------------------------------------------------------------- light curves for new sectors

def _official(target: str, sectors: list[int], dest: Path) -> dict[int, tuple[str, object]]:
    """Official light curves for the given sectors: SPOC 2-min first, then TESS-SPOC FFI."""
    import lightkurve as lk
    got = {}
    for author, fn in (("SPOC", _spoc_direct), ("TESS-SPOC", _tess_spoc_direct)):
        want = [s for s in sectors if s not in got]
        if not want:
            break
        try:
            rows = fn(target, dest / author.lower(), sectors=want)
        except Exception:  # noqa: BLE001  (a missing product is not an error here)
            continue
        for row in rows:
            try:
                lc = lk.read(str(row.path), quality_bitmask="default").remove_nans()
            except Exception:  # noqa: BLE001
                continue
            sec = int(lc.meta.get("SECTOR", -1))
            if sec in want and len(lc) > 0:
                got[sec] = (author, lc, Path(row.path).name)
    return got


def tesscut_photometry(target: str, sector: int, ra: float, dec: float, dest: Path,
                       cutout: int = 11, ap_radius_px: float = 1.2) -> tuple[np.ndarray, np.ndarray, dict]:
    """Simple-aperture photometry on a TESSCut cutout: pixels within ap_radius_px of the star,
    background = median of pixels > 3 px away. Returns time, normalised flux, info."""
    import lightkurve as lk
    # A cutout already on disk is read directly: the MAST TESSCut search can time out for an hour.
    cached = sorted(Path(dest).rglob(f"tess-s{int(sector):04d}-*_{ra:.6f}_{dec:.6f}_{cutout}x{cutout}_astrocut.fits"))
    if cached:
        tpf = lk.read(str(cached[0]))
    else:
        sr = lk.search_tesscut(target, sector=sector)
        if len(sr) == 0:
            raise DataUnavailable(f"no TESSCut cutout for {target} sector {sector}")
        tpf = sr[0].download(cutout_size=cutout, download_dir=str(dest))
    q = tpf.quality == 0
    t = tpf.time.value[q]
    f = np.asarray(tpf.flux.value[q], float)
    ok = np.isfinite(t) & np.all(np.isfinite(f.reshape(len(t), -1)), axis=1)
    t, f = t[ok], f[ok]
    rows, cols = np.indices(f.shape[1:])
    x, y = tpf.wcs.world_to_pixel_values(ra, dec)
    r = np.hypot(cols - x, rows - y)
    ap, bk = r <= ap_radius_px, r > 3.0
    if ap.sum() == 0 or bk.sum() < 5:
        raise DataUnavailable(f"bad aperture for {target} sector {sector}")
    bkg = np.median(f[:, bk], axis=1)
    flux = (f[:, ap] - bkg[:, None]).sum(axis=1)
    med = np.nanmedian(flux)
    if not np.isfinite(med) or med <= 0:
        raise DataUnavailable(f"non-positive aperture flux for {target} sector {sector}")
    info = {"sector": int(sector), "author": "TESSCut aperture photometry (this package)",
            "n_pixels": int(ap.sum()), "n_points": int(len(t)),
            "cadence_s": round(float(np.median(np.diff(t))) * 86400.0, 1) if len(t) > 1 else None,
            "file": Path(tpf.path).name if getattr(tpf, "path", None) else None}
    return t, flux / med, info


def new_sector_lightcurve(target: str, sectors: list[int], ra: float, dec: float,
                          cache_dir: Path, progress=None) -> LightCurveData:
    """Light curve made only of the given sectors (official products where they exist)."""
    dest = Path(cache_dir) / "scout"
    dest.mkdir(parents=True, exist_ok=True)
    times, fluxes, errs, secs, prov = [], [], [], [], []
    official = _official(target, sectors, dest)
    for s in sectors:
        try:
            if s in official:
                author, lc, fname = official[s]
                t, fl = lc.time.value, lc.flux.value / np.nanmedian(lc.flux.value)
                info = {"sector": s, "author": author, "file": fname, "n_points": int(len(t)),
                        "cadence_s": round(float(np.median(np.diff(t))) * 86400.0, 1)}
            else:
                t, fl, info = tesscut_photometry(target, s, ra, dec, dest / "tesscut")
        except Exception as e:  # noqa: BLE001
            prov.append({"sector": s, "error": str(e)[:200]})
            if progress:
                progress(f"{target} sector {s}: {str(e)[:120]}")
            continue
        good = np.isfinite(t) & np.isfinite(fl)
        t, fl = t[good], fl[good]
        if len(t) < 50:
            prov.append({"sector": s, "error": "too few points"})
            continue
        sig = 1.4826 * np.median(np.abs(np.diff(fl) - np.median(np.diff(fl)))) / np.sqrt(2)
        if not np.isfinite(sig) or sig > MAX_POINT_SCATTER:
            # e.g. an aperture flux near zero after background subtraction: normalising by it
            # blows the scatter up to order 1; such a sector would only add noise
            prov.append({"sector": s, "error": f"point scatter {sig:.3g} above {MAX_POINT_SCATTER}; sector dropped",
                         "author": info.get("author")})
            if progress:
                progress(f"{target} sector {s}: dropped (point scatter {sig:.3g})")
            continue
        times.append(t); fluxes.append(fl); errs.append(np.full(len(t), max(sig, 1e-6)))
        secs.append(np.full(len(t), s)); prov.append(info)
        if progress:
            progress(f"{target} sector {s}: {info['author']}, {len(t)} points")
    if not times:
        raise DataUnavailable(f"no usable data for {target} in sectors {sectors}: {prov}")
    t = np.concatenate(times)
    o = np.argsort(t)
    return LightCurveData(target, t[o], np.concatenate(fluxes)[o], np.concatenate(errs)[o],
                          np.concatenate(secs)[o], provenance=prov, meta={"scout": True})


# ---------------------------------------------------------------- ephemeris check

def check_ephemeris(lc: LightCurveData, period: float, t0: float, duration: float,
                    expected_depth: float | None = None, n_null: int = 300, seed: int = 0) -> dict:
    """Is there a dip at the predicted times in this light curve? (fractional depths)"""
    from .detrend import flatten
    from .search import refine_stats, transit_mask
    from .vetting import red_noise_beta

    mask = transit_mask(lc.time, period, t0, duration, factor=1.5)
    flat, _, _ = flatten(lc, window_days=max(0.75, 3 * duration * 1.5), mask=mask)
    ph = ((flat.time - t0 + 0.5 * period) % period) - 0.5 * period
    in_tr = np.abs(ph) < duration / 2
    epochs = sorted({int(e) for e in np.round((flat.time[in_tr] - t0) / period)})
    if not epochs:
        return {"status": "no_transit_in_data", "n_transits": 0,
                "note": "No predicted transit falls inside the new data."}
    st = refine_stats(flat, period, t0, duration)
    beta = red_noise_beta(flat, duration, period, t0)
    depth, err = st["depth"], st["depth_err"] * beta

    # random phases: same measurement where no transit is predicted
    rng = np.random.default_rng(seed)
    def depth_at(tt):
        """Box depth at reference time tt, or None when no data fall in any box (short data)."""
        php = ((flat.time - tt + 0.5 * period) % period) - 0.5 * period
        if not (np.abs(php) < duration / 2).any():
            return None
        try:
            return refine_stats(flat, period, tt, duration)["depth"]
        except ValueError:
            return None

    null = [d for d in (depth_at(t0 + sh) for sh in rng.uniform(0.1, 0.9, n_null) * period) if d is not None]
    if len(null) < 20:
        return {"status": "inconclusive", "n_transits": len(epochs), "epochs": epochs,
                "note": f"Too little data for a random-phase comparison ({len(null)} usable phases)."}
    null = np.array(null)
    z_null = float((depth - null.mean()) / null.std()) if null.std() > 0 else None

    # timing: where near the prediction is the dip deepest?
    offs = np.arange(-3 * duration, 3 * duration + 1e-9, duration / 6)
    scan = [depth_at(t0 + o) for o in offs]
    scan = [np.nan if d is None else d for d in scan]
    best = float(offs[int(np.nanargmax(scan))])

    out = {"n_transits": len(epochs), "epochs": epochs, "n_points": int(len(flat.time)),
           "depth": depth, "depth_err": err, "red_noise_beta": beta,
           "snr": depth / err if err > 0 else None,
           "null_depth_mean": float(null.mean()), "null_depth_std": float(null.std()),
           "z_vs_random_phases": z_null, "fraction_random_ge": float(np.mean(null >= depth)),
           "best_offset_hours": best * 24, "timing_scan_hours": [float(o * 24) for o in offs],
           "timing_scan_depth": [float(x) for x in scan]}
    # Verdict. Detection depths of marginal signals are biased high (the search picks the noise
    # that deepened them), and a box fit reads shallower than a limb-darkened transit; the 3-sigma
    # deficit uses the larger of the formal (beta-scaled) error and the random-phase scatter.
    present = z_null is not None and z_null >= 3 and abs(best) <= duration
    out["status"] = "dip_at_predicted_time" if present else "inconclusive"
    if expected_depth is not None:
        sd = max(err, float(null.std()))
        out["expected_depth"] = float(expected_depth)
        out["consistency_sigma"] = float((depth - expected_depth) / sd) if sd > 0 else None
        if not present and out["consistency_sigma"] is not None and out["consistency_sigma"] <= -3:
            out["status"] = "expected_dip_not_seen"
    # A dip of the expected size near, but not at, the predicted time usually means the period or
    # T0 is slightly off (errors grow with every orbit), not that the signal is gone.
    peak = float(np.nanmax(scan))
    peak_z = (peak - null.mean()) / null.std() if null.std() > 0 else 0.0
    out["offset_dip_depth"], out["offset_dip_z"] = peak, float(peak_z)
    if not present and abs(best) > duration / 2 and peak_z >= 3 and (
            expected_depth is None or peak >= 0.5 * expected_depth):
        out["status"] = "dip_offset_from_prediction"
        if present and out["consistency_sigma"] is not None and abs(out["consistency_sigma"]) >= 3:
            out["depth_differs"] = True
    out["note"] = {
        "dip_at_predicted_time": "A dip is present at the predicted times in data not used to find the "
                                 "signal. Consistent with a periodic transit; not a confirmation "
                                 "(blends are not excluded).",
        "expected_dip_not_seen": "The new data show no dip at the predicted times and rule out one as "
                                 "deep as found before (wrong ephemeris, or the signal was not real).",
        "inconclusive": "The new data neither show the dip clearly nor rule it out.",
        "dip_offset_from_prediction": "No dip at the predicted times, but one of about the expected depth "
                                      "appears offset from them (see best_offset_hours). The ephemeris is "
                                      "probably slightly wrong: refit the period with all data and test the "
                                      "refit on data it did not use before drawing a conclusion.",
    }[out["status"]] + (" The depth differs from the one found before by 3 sigma or more."
                        if out.get("depth_differs") else "")
    return to_jsonable(out)


# ---------------------------------------------------------------- candidates in run directories

def candidates_from_runs(runs_dir: Path, classes=("new_candidate",), pattern: str = "*") -> list[dict]:
    """Signals worth re-checking: one entry per (target, period), from candidates/*.json."""
    seen, out = set(), []
    for f in sorted(Path(runs_dir).glob(f"{pattern}/candidates/*.json")):
        try:
            c = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if c.get("classification") not in classes:
            continue
        s, st = c.get("signal") or {}, c.get("star") or {}
        if not s.get("period") or st.get("ra") is None:
            continue
        key = (c["target"], round(float(s["period"]), 4))
        if key in seen:
            continue
        seen.add(key)
        used = sorted({int(p["sector"]) for p in c.get("data_provenance") or []
                       if isinstance(p, dict) and p.get("sector") is not None and not p.get("error")})
        out.append({"target": c["target"], "signal_id": c.get("signal_id"), "run": f.parts[-3],
                    "classification": c.get("classification"),
                    "period": float(s["period"]), "t0": float(s["t0"]), "duration": float(s["duration"]),
                    "depth": float(s["depth"]), "ra": float(st["ra"]), "dec": float(st["dec"]),
                    "used_sectors": used})
    return out


def scout_sectors(entries: list[dict], cache_dir: Path, check: bool = True, progress=None) -> dict:
    """For each entry (target, ra, dec, used_sectors and optionally an ephemeris): new sectors,
    and, with check=True and an ephemeris, the dip measured in the new sectors only."""
    results = []
    for e in entries:
        r = {k: e.get(k) for k in ("target", "signal_id", "run", "classification", "period", "t0",
                                   "duration", "depth", "used_sectors")}
        try:
            avail = ffi_sectors(e["ra"], e["dec"])
        except DataUnavailable as err:
            r.update(status="error", error=str(err))
            results.append(r)
            continue
        used = set(e.get("used_sectors") or [])
        new = [s for s in avail if s not in used]
        r.update(ffi_sectors=avail, new_sectors=new)
        if progress:
            progress(f"{e['target']}: {len(avail)} FFI sectors, {len(new)} not used before")
        if check and new and e.get("period"):
            try:
                lc = new_sector_lightcurve(e["target"], new, e["ra"], e["dec"], cache_dir, progress)
                r["new_data"] = lc.provenance
                r["check"] = check_ephemeris(lc, e["period"], e["t0"], e["duration"], e.get("depth"))
            except Exception as err:  # noqa: BLE001
                r["check"] = {"status": "error", "error": str(err)[:300]}
        results.append(r)
    return to_jsonable({"kind": "scout_sectors", "checked_utc": _utc(), "results": results})


def write_report(report: dict, home: Path) -> Path:
    d = Path(home) / "scout"
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    p = d / f"{report.get('kind', 'scout')}-{stamp}.json"
    p.write_text(json.dumps(report, indent=1))
    (d / f"latest_{report.get('kind', 'scout')}.json").write_text(json.dumps(report, indent=1))
    return p


# ---------------------------------------------------------------- new stars to search

BUILDERS = {
    "2min": "scripts/build_search_list.py",       # SPOC 2-min stars, Tmag 8-11 (see script)
    "mdwarf-ffi": "scripts/build_ffi_mdwarf_list.py",
}


def propose_targets(kind: str, n: int, runs_dir: Path, out: Path, extra_args: list[str] | None = None,
                    progress=None) -> dict:
    """Build a list of n stars never searched before. Uses the repo's list builders (which drop
    TOIs, CTOIs and known hosts), asks for more than n, and removes every star any run tried."""
    if kind not in BUILDERS:
        raise ValueError(f"kind must be one of {sorted(BUILDERS)}")
    done = searched_targets(runs_dir)
    tmp = Path(out).with_suffix(".pool.txt")
    cmd = [sys.executable, str(REPO / BUILDERS[kind]), "--n", str(n + len(done) + 50), "--out", str(tmp),
           *(extra_args or [])]
    if progress:
        progress("running " + " ".join(cmd[1:]))
    subprocess.run(cmd, check=True)
    pool = [canonical_target(x.strip()) for x in tmp.read_text().splitlines()
            if x.strip() and not x.strip().startswith("#")]
    fresh = [t for t in pool if t not in done][:n]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("\n".join(fresh) + "\n")
    pool_meta = tmp.with_suffix(".meta.json")
    meta = {"kind": kind, "builder": BUILDERS[kind], "argv": cmd[1:], "created_utc": _utc(),
            "n_requested": n, "n": len(fresh), "n_pool": len(pool),
            "n_already_searched_removed": sum(t in done for t in pool),
            "builder_meta": json.loads(pool_meta.read_text()) if pool_meta.exists() else None}
    Path(out).with_suffix(".meta.json").write_text(json.dumps(meta, indent=1))
    tmp.unlink(missing_ok=True)
    pool_meta.unlink(missing_ok=True)
    return {"list": str(out), **meta}
