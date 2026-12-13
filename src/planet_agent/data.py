"""Fetching and caching light curves, with a provenance record for every file.

Online: light curves come from MAST through lightkurve. Each downloaded FITS
file is recorded with its sector, pipeline, data release and SHA-256 checksum.

Offline (e.g. Slurm compute nodes without internet): run ``planet-agent prefetch``
on a login node first. Cached arrays are then read from ``<home>/cache``.
"""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .provenance import sha256_file, to_jsonable


class DataUnavailable(RuntimeError):
    """Raised when data cannot be fetched (offline, network blocked, no products)."""


@dataclass
class LightCurveData:
    target: str
    time: np.ndarray            # BTJD (BJD - 2457000) for TESS
    flux: np.ndarray            # normalised to ~1 per sector
    flux_err: np.ndarray
    sector: np.ndarray          # sector/quarter per cadence (-1 if unknown)
    provenance: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        self.time = np.asarray(self.time, float)
        self.flux = np.asarray(self.flux, float)
        self.flux_err = np.asarray(self.flux_err, float)
        self.sector = np.asarray(self.sector, int)

    @property
    def baseline(self) -> float:
        return float(self.time.max() - self.time.min()) if len(self.time) else 0.0

    def summary(self) -> dict:
        sectors = sorted(set(int(s) for s in np.unique(self.sector)))
        dt = np.nanmedian(np.diff(self.time)) if len(self.time) > 1 else float("nan")
        return to_jsonable({
            "target": self.target,
            "n_points": int(len(self.time)),
            "sectors": sectors,
            "time_start": float(self.time.min()) if len(self.time) else None,
            "time_end": float(self.time.max()) if len(self.time) else None,
            "baseline_days": round(self.baseline, 3),
            "cadence_minutes": round(float(dt) * 1440, 2) if np.isfinite(dt) else None,
            "point_scatter_ppm": round(float(np.nanstd(self.flux) * 1e6), 1),
            "median_error_ppm": round(float(np.nanmedian(self.flux_err) * 1e6), 1),
            "n_files": len(self.provenance),
        })

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, time=self.time, flux=self.flux, flux_err=self.flux_err,
                            sector=self.sector)
        path.with_suffix(".json").write_text(json.dumps(
            {"target": self.target, "provenance": self.provenance, "meta": to_jsonable(self.meta)},
            indent=2))

    @classmethod
    def load(cls, path: Path) -> "LightCurveData":
        d = np.load(path)
        info = json.loads(path.with_suffix(".json").read_text())
        return cls(info["target"], d["time"], d["flux"], d["flux_err"], d["sector"],
                   provenance=info.get("provenance", []), meta=info.get("meta", {}))


def parse_tic(target: str | int) -> int | None:
    """'TIC 261136679', 'tic261136679', 261136679 -> 261136679. Other names -> None."""
    if isinstance(target, (int, np.integer)):
        return int(target)
    m = re.fullmatch(r"\s*(?:TIC)?[\s_-]*(\d{3,})\s*", str(target), flags=re.I)
    return int(m.group(1)) if m else None


def canonical_target(target: str | int) -> str:
    tic = parse_tic(target)
    return f"TIC {tic}" if tic is not None else str(target).strip()


def _cache_key(target: str, mission: str, author: str, exptime, sectors,
               flux_column: str = "pdcsap_flux") -> str:
    s = "all" if not sectors else "-".join(str(x) for x in sorted(sectors))
    # the default flux column keeps the old key, so existing caches stay valid
    fc = "" if flux_column == "pdcsap_flux" else f"_{flux_column}"
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{target}_{mission}_{author}_{exptime}_{s}{fc}")


TESS_SPOC_URL = ("https://archive.stsci.edu/hlsps/tess-spoc/s{s:04d}/target/{a}/{b}/{c}/{d}/"
                 "hlsp_tess-spoc_tess_phot_{tic:016d}-s{s:04d}_tess_v1_lc.fits")


class _LocalRow:
    """Quacks like a lightkurve search row: .download() reads an already-downloaded file."""

    def __init__(self, path: Path):
        self.path = path

    def download(self, download_dir=None, flux_column="pdcsap_flux", quality_bitmask="default"):
        import lightkurve as lk
        return lk.read(str(self.path), flux_column=flux_column, quality_bitmask=quality_bitmask)


def _tess_spoc_direct(target: str, dest: Path, sectors=None, progress=None, max_sector: int = 110):
    """Download every TESS-SPOC FFI light curve of a star straight from the HLSP file tree."""
    tic = int(str(target).replace("TIC", "").strip())
    z = f"{tic:016d}"
    secs = list(sectors) if sectors else list(range(1, max_sector + 1))
    items = [(s, TESS_SPOC_URL.format(s=s, a=z[0:4], b=z[4:8], c=z[8:12], d=z[12:16], tic=tic)) for s in secs]
    found = _download_many(items, dest)
    if progress:
        progress(f"TESS-SPOC direct: {len(found)} sectors ({', '.join(str(s) for s, _ in sorted(found))})")
    return [_LocalRow(p) for _, p in sorted(found)]


SPOC_URL = ("https://archive.stsci.edu/missions/tess/tid/s{s:04d}/{a}/{b}/{c}/{d}/"
            "tess{ts}-s{s:04d}-{tic:016d}-{scid}-s_lc.fits")
_SPOC_SECTORS_FILE = Path(__file__).with_name("spoc_sectors.json")


def spoc_sector_table(extra_dirs=()) -> dict[int, dict]:
    """Per-sector filename parts of SPOC 2-min light curves: shipped table plus any learned
    from files already downloaded through MAST (lightkurve keeps the original names)."""
    table = {int(k): v for k, v in json.loads(_SPOC_SECTORS_FILE.read_text())["sectors"].items()}
    pat = re.compile(r"tess(\d+)-s(\d{4})-\d{16}-(\d{4})-s_lc\.fits$")
    for d in extra_dirs:
        if not Path(d).exists():
            continue
        for f in Path(d).rglob("*-s_lc.fits"):
            m = pat.search(f.name)
            if m:
                table.setdefault(int(m.group(2)), {"timestamp": m.group(1), "scid": m.group(3)})
    return table


def _spoc_direct(target: str, dest: Path, sectors=None, progress=None):
    """Download a star's SPOC 2-min light curves straight from the MAST file tree.

    Only sectors in the filename table can be tried; progress says how many, so a reader
    knows data may be missing for sectors whose file naming is not yet known."""
    tic = int(str(target).replace("TIC", "").strip())
    z = f"{tic:016d}"
    table = spoc_sector_table([dest.parent])
    want = [s for s in (sectors or sorted(table)) if s in table]
    items = [(s, SPOC_URL.format(s=s, a=z[0:4], b=z[4:8], c=z[8:12], d=z[12:16], tic=tic,
                                 ts=table[s]["timestamp"], scid=table[s]["scid"])) for s in want]
    found = _download_many(items, dest)
    if progress:
        progress(f"SPOC direct: {len(found)} sectors with data out of {len(want)} with known file names")
    return [_LocalRow(p) for _, p in sorted(found)]


def _download_many(items, dest: Path, threads: int = 8):
    """GET each (sector, url) into dest; 404 means no data for that sector."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    import requests
    dest.mkdir(parents=True, exist_ok=True)

    def one(item):
        sec, u = item
        out = dest / u.rsplit("/", 1)[1]
        if out.exists() and out.stat().st_size > 0:
            return sec, out
        for k in range(4):
            try:
                r = requests.get(u, timeout=120)
                if r.status_code == 404:
                    return sec, None
                r.raise_for_status()
                tmp = out.with_suffix(".part")
                tmp.write_bytes(r.content)
                tmp.replace(out)
                return sec, out
            except requests.RequestException:
                time.sleep(5 * 2 ** k)
        raise RuntimeError(f"could not download {u}")
    with ThreadPoolExecutor(threads) as ex:
        return [(s, p) for s, p in ex.map(one, items) if p is not None]


def _retry(fn, what: str, progress=None, attempts: int = 5, base_delay: float = 20.0):
    """Call fn, retrying with exponential backoff and jitter (MAST rejects bursts of requests
    from many parallel Slurm tasks with 'Request failed' or timeouts)."""
    import random
    import time
    last = None
    for k in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - network errors come in many types
            last = e
            if k == attempts - 1:
                break
            wait = base_delay * 2 ** k * (0.5 + random.random())
            if progress:
                progress(f"{what} failed ({type(e).__name__}); retry {k + 1}/{attempts - 1} in {wait:.0f} s")
            time.sleep(wait)
    raise DataUnavailable(f"{what} failed after {attempts} attempts: {last}") from last


def fetch_lightcurve(target: str | int, cache_dir: Path, mission: str = "TESS",
                     author: str = "SPOC", exptime: int | None = 120,
                     sectors: list[int] | None = None, flux_column: str = "pdcsap_flux",
                     offline: bool = False, progress=None) -> LightCurveData:
    """Fetch (or read from cache) all matching light curves for a target and stitch them."""
    target = canonical_target(target)
    key = _cache_key(target, mission, author, exptime, sectors, flux_column)
    cached = Path(cache_dir) / "lightcurves" / f"{key}.npz"
    if cached.exists():
        lc = LightCurveData.load(cached)
        lc.meta["from_cache"] = str(cached)
        return lc
    if offline:
        raise DataUnavailable(
            f"{target} is not in the cache and offline mode is on. "
            f"Run `planet-agent prefetch {target.replace(' ', '')}` on a machine with internet.")

    try:
        import lightkurve as lk
    except ImportError as e:  # pragma: no cover
        raise DataUnavailable("lightkurve is not installed") from e

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        kw = dict(mission=mission, author=author)
        if exptime:
            kw["exptime"] = exptime
        if sectors:
            kw["sector" if mission.upper() == "TESS" else "quarter"] = sectors
        sr = None
        if mission.upper() == "TESS" and author.upper() == "SPOC" and exptime == 120:
            try:
                sr = _spoc_direct(target, Path(cache_dir) / "mast" / "spoc", sectors, progress)
            except Exception as e:  # noqa: BLE001 - fall back to the normal search
                if progress:
                    progress(f"direct SPOC download failed ({e}); using MAST search")
                sr = None
        if not sr and mission.upper() == "TESS" and author.upper() == "TESS-SPOC":
            # Direct download from the static HLSP file tree: no MAST search API needed
            # (that API is the bottleneck for big batches and is sometimes down).
            try:
                sr = _tess_spoc_direct(target, Path(cache_dir) / "mast" / "tess-spoc", sectors, progress)
            except Exception as e:  # noqa: BLE001 - fall back to the normal search
                if progress:
                    progress(f"direct TESS-SPOC download failed ({e}); using MAST search")
                sr = None
        if not sr:
            sr = _retry(lambda: lk.search_lightcurve(target, **kw), f"MAST search for {target}", progress)
        if len(sr) == 0:
            raise DataUnavailable(
                f"No {mission} {author} light curves (exptime={exptime}) found for {target}.")
        download_dir = Path(cache_dir) / "mast"
        download_dir.mkdir(parents=True, exist_ok=True)
        times, fluxes, errs, secs, prov = [], [], [], [], []
        for i, row in enumerate(sr):
            if progress:
                progress(f"downloading {i + 1}/{len(sr)}")
            try:
                lc = _retry(lambda: row.download(download_dir=str(download_dir), flux_column=flux_column,
                                                 quality_bitmask="default"),
                            f"download {i + 1} for {target}", progress, attempts=3)
            except DataUnavailable as e:  # one bad file should not kill the target
                prov.append({"error": str(e), "row": i})
                continue
            if lc is None:
                continue
            lc = lc.remove_nans()
            if len(lc) == 0:
                continue
            med = np.nanmedian(lc.flux.value)
            sec = lc.meta.get("SECTOR", lc.meta.get("QUARTER", lc.meta.get("CAMPAIGN", -1)))
            times.append(lc.time.value)
            fluxes.append(lc.flux.value / med)
            errs.append(lc.flux_err.value / med)
            secs.append(np.full(len(lc), int(sec) if sec is not None else -1))
            fn = lc.meta.get("FILENAME")
            entry = {
                "sector": sec, "author": author, "exptime": exptime, "flux_column": flux_column,
                "file": Path(fn).name if fn else None,
                "data_release": lc.meta.get("DATA_REL"), "procver": lc.meta.get("PROCVER"),
                "origin": lc.meta.get("ORIGIN"), "n_points": int(len(lc)),
                # measured from the data: "exptime" above is what was requested, and the direct
                # FFI download does not filter on it
                "cadence_s": (round(float(np.median(np.diff(lc.time.value))) * 86400.0, 1)
                              if len(lc) > 1 else None),
            }
            if fn and Path(fn).exists():
                entry["sha256"] = sha256_file(fn)
            prov.append(entry)
        if not times:
            raise DataUnavailable(f"All downloads failed for {target}: {prov}")

    t = np.concatenate(times)
    order = np.argsort(t)
    meta = {"mission": mission, "author": author, "exptime": exptime, "flux_column": flux_column}
    out = LightCurveData(target, t[order], np.concatenate(fluxes)[order],
                         np.concatenate(errs)[order], np.concatenate(secs)[order],
                         provenance=prov, meta=meta)
    out.save(cached)
    return out


def load_lightcurve_file(path: str | Path, target: str | None = None) -> LightCurveData:
    """Load a local light curve: a lightkurve-readable FITS file or a CSV with time,flux[,flux_err]."""
    path = Path(path)
    target = target or path.stem
    if path.suffix.lower() in (".fits", ".fit", ".fz"):
        import lightkurve as lk
        lc = lk.read(str(path)).remove_nans()
        med = np.nanmedian(lc.flux.value)
        sec = lc.meta.get("SECTOR", -1)
        return LightCurveData(target, lc.time.value, lc.flux.value / med, lc.flux_err.value / med,
                              np.full(len(lc), int(sec) if sec is not None else -1),
                              provenance=[{"file": path.name, "sha256": sha256_file(path)}])
    arr = np.genfromtxt(path, delimiter=",", names=True)
    names = arr.dtype.names
    t = arr[names[0]]
    f = arr[names[1]]
    e = arr[names[2]] if len(names) > 2 else np.full_like(f, np.nanstd(f))
    good = np.isfinite(t) & np.isfinite(f) & np.isfinite(e)
    med = np.nanmedian(f[good])
    return LightCurveData(target, t[good], f[good] / med, e[good] / med, np.full(good.sum(), -1),
                          provenance=[{"file": path.name, "sha256": sha256_file(path)}])


SUN = {"Teff": 5772.0, "rad": 1.0, "mass": 1.0, "logg": 4.438}


def fetch_star(target: str | int, cache_dir: Path, offline: bool = False) -> dict:
    """Stellar parameters from the TESS Input Catalog. Falls back to solar values, flagged."""
    tic = parse_tic(target)
    cache = Path(cache_dir) / "stars" / f"{tic}.json"
    if tic is not None and cache.exists():
        return json.loads(cache.read_text())
    star = {"tic": tic, "source": "default (solar values; TIC lookup unavailable)", **SUN,
            "Tmag": None, "ra": None, "dec": None, "assumed": True}
    if tic is None or offline:
        return _finish_star(star)
    try:
        from astroquery.mast import Catalogs
        r = _retry(lambda: Catalogs.query_criteria(catalog="Tic", ID=tic), f"TIC lookup for {tic}",
                   attempts=3, base_delay=10.0)
        if len(r):
            row = r[0]

            def g(k):
                try:
                    v = float(row[k])
                    return v if np.isfinite(v) else None
                except (KeyError, TypeError, ValueError):
                    return None
            star.update({
                "source": "TIC v8.2 via MAST", "assumed": False,
                "Teff": g("Teff") or SUN["Teff"], "e_Teff": g("e_Teff"),
                "rad": g("rad") or SUN["rad"], "e_rad": g("e_rad"),
                "mass": g("mass") or SUN["mass"], "e_mass": g("e_mass"),
                "logg": g("logg") or SUN["logg"], "rho": g("rho"),
                "Tmag": g("Tmag"), "ra": g("ra"), "dec": g("dec"),
                "gaia_id": str(row["GAIA"]) if "GAIA" in row.colnames else None,
                "missing_from_tic": [k for k in ("Teff", "rad", "mass") if g(k) is None],
            })
    except Exception as e:
        star["lookup_error"] = str(e)
    star = _finish_star(star)
    if not star.get("lookup_error"):
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(to_jsonable(star), indent=2))
    return star


def prefetch_stars(tics: list[int], cache_dir: Path, chunk: int = 200, progress=None) -> dict:
    """Bulk TIC look-up into the star cache, so batch jobs need no per-star MAST query."""
    from astroquery.mast import Catalogs
    todo = [t for t in tics if not (Path(cache_dir) / "stars" / f"{t}.json").exists()]
    done = 0
    for i in range(0, len(todo), chunk):
        part = todo[i:i + chunk]
        rows = _retry(lambda: Catalogs.query_criteria(catalog="Tic", ID=part), "bulk TIC lookup",
                      progress, attempts=4)
        by_id = {int(r["ID"]): r for r in rows}
        for t in part:
            if t not in by_id:
                continue
            row = by_id[t]

            def g(k, row=row):
                try:
                    v = float(row[k])
                    return v if np.isfinite(v) else None
                except (KeyError, TypeError, ValueError):
                    return None
            star = {"tic": t, "source": "TIC v8.2 via MAST", "assumed": False,
                    "Teff": g("Teff") or SUN["Teff"], "e_Teff": g("e_Teff"),
                    "rad": g("rad") or SUN["rad"], "e_rad": g("e_rad"),
                    "mass": g("mass") or SUN["mass"], "e_mass": g("e_mass"),
                    "logg": g("logg") or SUN["logg"], "rho": g("rho"),
                    "Tmag": g("Tmag"), "ra": g("ra"), "dec": g("dec"),
                    "gaia_id": str(row["GAIA"]) if "GAIA" in row.colnames else None,
                    "missing_from_tic": [k for k in ("Teff", "rad", "mass") if g(k) is None]}
            star = _finish_star(star)
            f = Path(cache_dir) / "stars" / f"{t}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(to_jsonable(star), indent=2))
            done += 1
        if progress:
            progress(f"stars: {min(i + chunk, len(todo))}/{len(todo)} looked up")
    return {"requested": len(tics), "already_cached": len(tics) - len(todo), "written": done}


def _finish_star(star: dict) -> dict:
    # Density in solar units if not given (TIC rho is in solar units).
    if not star.get("rho"):
        star["rho"] = star["mass"] / star["rad"] ** 3
    for k, frac in (("e_Teff", 0.03), ("e_rad", 0.1), ("e_mass", 0.1)):
        if not star.get(k):
            base = star[{"e_Teff": "Teff", "e_rad": "rad", "e_mass": "mass"}[k]]
            star[k] = frac * base
    return to_jsonable(star)
