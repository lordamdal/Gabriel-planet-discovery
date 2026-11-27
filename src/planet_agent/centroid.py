"""Difference-image centroid test from TESS target pixel files.

If the star that dims is not the target, the in-transit minus out-of-transit
image is centred on another pixel. This is a coarse check (TESS pixels are
21 arcsec); a pass does not rule out blends closer than ~1 pixel.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np

from .provenance import sha256_file, to_jsonable

TESS_PIXEL_ARCSEC = 21.0


def _centroid(img):
    img = np.where(np.isfinite(img), img, 0.0)
    img = np.clip(img, 0, None)
    s = img.sum()
    if s <= 0:
        return np.nan, np.nan
    yy, xx = np.indices(img.shape)
    return float((yy * img).sum() / s), float((xx * img).sum() / s)


def difference_image_offset(times, cube, period, t0, duration):
    ph = ((times - t0 + 0.5 * period) % period) - 0.5 * period
    inn = np.abs(ph) < duration / 2
    oot = (np.abs(ph) > duration) & (np.abs(ph) < 3 * duration)
    if inn.sum() < 5 or oot.sum() < 5:
        return None
    img_out = np.nanmedian(cube[oot], axis=0)
    img_in = np.nanmedian(cube[inn], axis=0)
    diff = img_out - img_in
    cy_o, cx_o = _centroid(img_out)
    cy_d, cx_d = _centroid(diff)
    off = float(np.hypot(cy_d - cy_o, cx_d - cx_o))
    return {"offset_pixels": off, "offset_arcsec": off * TESS_PIXEL_ARCSEC,
            "n_in": int(inn.sum()), "n_out": int(oot.sum()),
            "diff_peak_pixel": [int(v) for v in np.unravel_index(np.nanargmax(diff), diff.shape)],
            "out_centroid": [cy_o, cx_o], "diff_centroid": [cy_d, cx_d]}


def centroid_test(target: str, signal: dict, cache_dir: Path, sectors=None, max_files: int = 4,
                  threshold_arcsec: float = 15.0, offline: bool = False) -> dict:
    if offline:
        return {"status": "unavailable", "error": "offline mode (target pixel files not cached)"}
    import lightkurve as lk
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            sr = lk.search_targetpixelfile(target, mission="TESS", author="SPOC", exptime=120,
                                           sector=sectors)
        except Exception as e:
            return {"status": "unavailable", "error": f"TPF search failed: {e}"}
        if len(sr) == 0:
            return {"status": "unavailable", "error": "no SPOC 2-min target pixel files"}
        per_sector, files = [], []
        for row in sr[:max_files]:
            try:
                tpf = row.download(download_dir=str(Path(cache_dir) / "mast"), quality_bitmask="default")
            except Exception as e:
                per_sector.append({"error": str(e)})
                continue
            t = tpf.time.value
            cube = tpf.flux.value
            good = np.isfinite(t) & np.isfinite(cube).any(axis=(1, 2))
            r = difference_image_offset(t[good], cube[good], signal["period"], signal["t0"],
                                        signal["duration"])
            if r is None:
                continue
            r["sector"] = tpf.meta.get("SECTOR")
            per_sector.append(r)
            fn = tpf.meta.get("FILENAME")
            if fn and Path(fn).exists():
                files.append({"file": Path(fn).name, "sha256": sha256_file(fn)})
    offs = [p["offset_arcsec"] for p in per_sector if "offset_arcsec" in p]
    if not offs:
        return {"status": "unavailable", "error": "no sector had enough in-transit cadences",
                "per_sector": per_sector}
    med = float(np.median(offs))
    return to_jsonable({
        "status": "checked", "median_offset_arcsec": med, "threshold_arcsec": threshold_arcsec,
        "passed": med < threshold_arcsec, "per_sector": per_sector, "files": files,
        "meaning": "Offset between the out-of-transit and difference-image centroids. Large "
                   "offsets mean a nearby star is the likely source.",
        "caveat": "Flux-weighted centroids are biased by crowding; treat a pass as 'not ruled "
                  "out', not as proof the target is the source.",
    })
