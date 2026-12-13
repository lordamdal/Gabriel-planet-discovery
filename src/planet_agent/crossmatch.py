"""Cross-match a signal against known planets, TOIs, community TOIs, eclipsing binaries and Gaia.

A catalogue that could not be checked is reported as ``unavailable``, never as
"no match". A signal is only called *not previously known* when every core
catalogue was actually checked.
"""

from __future__ import annotations

import csv
import io
import json
import os
import time
from pathlib import Path

import numpy as np

from .data import parse_tic
from .provenance import to_jsonable, utcnow

EXOARCHIVE_TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
EXOFOP_CTOI = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"
TESS_EB_VIZIER = "J/ApJS/258/16"          # Prsa et al. 2022, TESS eclipsing binaries (sectors 1-26)
HARMONICS = (1.0, 2.0, 3.0, 0.5, 1 / 3, 1.5, 2 / 3)
CORE_CATALOGS = ("confirmed_planets", "toi", "ctoi")


def period_match(p_signal: float, p_known: float, tol: float = 0.005) -> float | None:
    """Return the ratio p_signal/p_known if it is within tol of a simple harmonic."""
    if not p_known or not np.isfinite(p_known) or p_known <= 0:
        return None
    r = p_signal / p_known
    for h in HARMONICS:
        if abs(r - h) / h < tol:
            return h
    return None


def _http_get(url: str, params: dict | None = None, timeout: int = 60) -> str:
    import requests
    r = requests.get(url, params=params, timeout=timeout)
    r.raise_for_status()
    return r.text


def _tap(query: str) -> list[dict]:
    txt = _http_get(EXOARCHIVE_TAP, {"query": query, "format": "json"})
    return json.loads(txt)


def _cached(cache_dir: Path, name: str, max_age_h: float, fetch):
    p = Path(cache_dir) / "catalogs" / name
    if p.exists() and (time.time() - p.stat().st_mtime) < max_age_h * 3600:
        return p.read_text(), {"cached_file": str(p), "retrieved_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(p.stat().st_mtime))}
    txt = fetch()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")   # atomic: parallel Slurm tasks share the cache
    tmp.write_text(txt)
    os.replace(tmp, p)
    return txt, {"cached_file": str(p), "retrieved_utc": utcnow()}


def check_confirmed(tic: int, period: float, cache_dir: Path) -> dict:
    q = ("select pl_name,pl_orbper,pl_tranmid,pl_trandep,disc_facility,tic_id from pscomppars "
         f"where tic_id='TIC {tic}'")
    txt, meta = _cached(cache_dir, f"ps_{tic}.json", 24, lambda: json.dumps(_tap(q)))
    rows = json.loads(txt)
    matches = [dict(r, harmonic=period_match(period, r.get("pl_orbper"))) for r in rows]
    return {"status": "checked", "source": "NASA Exoplanet Archive pscomppars", **meta,
            "n_known_in_system": len(rows), "known": matches,
            "matches": [m for m in matches if m["harmonic"] is not None]}


def check_toi(tic: int, period: float, cache_dir: Path) -> dict:
    q = ("select toi,tid,pl_orbper,pl_tranmid,pl_trandep,tfopwg_disp,toi_created from toi "
         f"where tid={tic}")
    txt, meta = _cached(cache_dir, f"toi_{tic}.json", 24, lambda: json.dumps(_tap(q)))
    rows = json.loads(txt)
    matches = [dict(r, harmonic=period_match(period, r.get("pl_orbper"))) for r in rows]
    return {"status": "checked", "source": "NASA Exoplanet Archive TOI table", **meta,
            "n_tois_on_star": len(rows), "tois": matches,
            "matches": [m for m in matches if m["harmonic"] is not None],
            "dispositions": sorted({str(r.get("tfopwg_disp")) for r in rows})}


def check_ctoi(tic: int, period: float, cache_dir: Path) -> dict:
    txt, meta = _cached(cache_dir, "exofop_ctoi.csv", 24, lambda: _http_get(EXOFOP_CTOI, timeout=120))
    reader = csv.DictReader(io.StringIO(txt))
    cols = reader.fieldnames or []
    tic_col = next((c for c in cols if c.strip().lower() in ("tic id", "tic")), None)
    per_col = next((c for c in cols if c.strip().lower().startswith("period") and "err" not in c.lower()), None)
    if tic_col is None:
        return {"status": "unavailable", "error": f"unexpected ExoFOP CTOI columns: {cols[:8]}", **meta}
    rows = [r for r in reader if parse_tic(r.get(tic_col, "")) == tic]
    out = []
    for r in rows:
        try:
            p = float(r.get(per_col) or "nan")
        except ValueError:
            p = float("nan")
        out.append({"ctoi": r.get("CTOI"), "period": p, "harmonic": period_match(period, p),
                    "user_disposition": r.get("User Disposition"), "notes": r.get("Notes")})
    return {"status": "checked", "source": "ExoFOP-TESS CTOI list", **meta, "n_ctois_on_star": len(out),
            "ctois": out, "matches": [m for m in out if m["harmonic"] is not None]}


VIZIER_MIRRORS = ("vizier.cds.unistra.fr", "vizier.cfa.harvard.edu")


def _fetch_tess_eb_table() -> str:
    """Whole Prsa+ 2022 catalogue (~4600 rows) as TSV; tries VizieR mirrors in turn."""
    errors = []
    for host in VIZIER_MIRRORS:
        url = (f"https://{host}/viz-bin/asu-tsv?-source={TESS_EB_VIZIER}&-out.max=unlimited"
               "&-out=TIC,Per,Morph,Tmag")
        try:
            txt = _http_get(url, timeout=120)
            if "\tPer" in txt or "TIC\tPer" in txt:
                return f"# source: {url}\n" + txt
            errors.append(f"{host}: unexpected response")
        except Exception as e:  # noqa: BLE001 - try the next mirror
            errors.append(f"{host}: {type(e).__name__}: {e}")
    raise RuntimeError("all VizieR mirrors failed: " + "; ".join(errors))


def _parse_tess_eb(txt: str) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    header = None
    for line in txt.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split("\t")]
        if header is None:
            header = cols
            continue
        if not cols[0] or not cols[0].isdigit():
            continue                      # units and dashes rows
        d = dict(zip(header, cols))
        try:
            per = float(d.get("Per") or "nan")
        except ValueError:
            per = float("nan")
        morph = d.get("Morph")
        out.setdefault(int(d["TIC"]), []).append(
            {"period": per if per == per else None,
             "morph": float(morph) if morph not in (None, "") else None})
    return out


def check_tess_eb(tic: int, period: float, cache_dir: Path) -> dict:
    txt, meta = _cached(cache_dir, "tess_ebs_prsa2022.tsv", 24 * 30, _fetch_tess_eb_table)
    rows = _parse_tess_eb(txt).get(int(tic), [])
    for r in rows:
        r["harmonic"] = period_match(period, r["period"]) if r["period"] else None
    return {"status": "checked", "source": f"VizieR {TESS_EB_VIZIER} (Prsa+ 2022, sectors 1-26)",
            "retrieved_utc": meta.get("retrieved_utc", utcnow()), "n_rows": len(rows), "rows": rows,
            "matches": [r for r in rows if r["harmonic"] is not None],
            "in_catalog": len(rows) > 0}


def check_gaia_neighbors(ra: float, dec: float, depth: float, radius_arcsec: float = 42.0) -> dict:
    """Gaia DR3 sources within ~2 TESS pixels that are bright enough to cause the dip if eclipsing."""
    from astropy import units as u
    from astropy.coordinates import SkyCoord
    from astroquery.gaia import Gaia
    Gaia.ROW_LIMIT = 200
    c = SkyCoord(ra=ra * u.deg, dec=dec * u.deg)
    job = Gaia.cone_search_async(c, radius=radius_arcsec * u.arcsec,
                                 columns=["source_id", "ra", "dec", "phot_g_mean_mag", "ruwe"])
    tab = job.get_results()
    if len(tab) == 0:
        return {"status": "checked", "source": "Gaia DR3", "n_sources": 0, "neighbors": []}
    sep = SkyCoord(ra=np.array(tab["ra"]) * u.deg, dec=np.array(tab["dec"]) * u.deg).separation(c).arcsec
    g = np.array(tab["phot_g_mean_mag"], float)
    t_idx = int(np.nanargmin(np.where(np.isfinite(g), sep + 0.0, np.inf)))
    g_t = g[t_idx]
    f_rel = 10 ** (-0.4 * (g - g_t))
    total = np.nansum(f_rel)
    neigh = []
    for i in range(len(tab)):
        if i == t_idx or not np.isfinite(g[i]):
            continue
        needed = depth * total / f_rel[i]          # eclipse depth the neighbour would need
        neigh.append({"source_id": str(tab["source_id"][i]), "sep_arcsec": round(float(sep[i]), 2),
                      "G": round(float(g[i]), 3), "delta_G": round(float(g[i] - g_t), 3),
                      "required_eclipse_depth": round(float(needed), 4),
                      "could_cause_signal": bool(needed < 1.0)})
    neigh.sort(key=lambda x: x["sep_arcsec"])
    return to_jsonable({
        "status": "checked", "source": "Gaia DR3 cone search", "radius_arcsec": radius_arcsec,
        "target_G": g_t, "target_ruwe": float(tab["ruwe"][t_idx]) if "ruwe" in tab.colnames else None,
        "flux_fraction_from_neighbors": float(1 - 1 / total),
        "n_sources": int(len(tab)), "n_possible_blend_sources": sum(n["could_cause_signal"] for n in neigh),
        "neighbors": neigh[:25]})


def crossmatch(target: str, signal: dict, star: dict, cache_dir: Path, offline: bool = False) -> dict:
    tic = parse_tic(target)
    P = float(signal["period"])
    results: dict = {}
    if tic is None:
        return {"status": "unavailable", "error": "cross-match needs a TIC ID", "is_known": None}
    checks = {"confirmed_planets": lambda: check_confirmed(tic, P, cache_dir),
              "toi": lambda: check_toi(tic, P, cache_dir),
              "ctoi": lambda: check_ctoi(tic, P, cache_dir),
              "tess_eclipsing_binaries": lambda: check_tess_eb(tic, P, cache_dir)}
    if star.get("ra") is not None and star.get("dec") is not None:
        checks["gaia_neighbors"] = lambda: check_gaia_neighbors(star["ra"], star["dec"],
                                                                max(signal.get("depth", 0), 1e-6))
    for name, fn in checks.items():
        if offline:
            results[name] = {"status": "unavailable", "error": "offline mode"}
            continue
        try:
            results[name] = fn()
        except Exception as e:
            results[name] = {"status": "unavailable", "error": f"{type(e).__name__}: {e}"}

    core_checked = all(results.get(c, {}).get("status") == "checked" for c in CORE_CATALOGS)
    matched = [c for c in results if results[c].get("matches")]
    eb = results.get("tess_eclipsing_binaries", {})
    if matched:
        is_known = True
    elif core_checked:
        is_known = False
    else:
        is_known = None          # cannot say
    summary = []
    for c in matched:
        for m in results[c]["matches"]:
            label = m.get("pl_name") or m.get("toi") or m.get("ctoi") or "EB catalogue entry"
            summary.append(f"{c}: {label} (period ratio {m['harmonic']:.3g})")
    if eb.get("in_catalog") and not eb.get("matches"):
        summary.append("Star is in the TESS eclipsing-binary catalogue at a different period.")
    if results.get("toi", {}).get("tois") and not results["toi"].get("matches"):
        summary.append("Star already has TOIs at other periods (multi-planet system or other signal).")
    blends = results.get("gaia_neighbors", {}).get("n_possible_blend_sources")
    if blends:
        summary.append(f"{blends} nearby Gaia source(s) are bright enough to cause this dip; "
                       "centroid analysis is needed.")
    return to_jsonable({"target": target, "signal_id": signal.get("id"), "period": P,
                        "is_known": is_known, "core_catalogs_checked": core_checked,
                        "unavailable": [c for c in results if results[c]["status"] != "checked"],
                        "summary": summary, "catalogs": results, "checked_utc": utcnow()})
