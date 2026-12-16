"""Product-path Bayer preview parity check (Studio load_photo / export_photo).

Runs one Studio source tree (base or candidate) on pinned RAW files and records,
per file and RAW setting:
  * the editor proxy  load_photo(path, PREVIEW=1560, raw_options)  (fit-to-screen proxy)
  * the full render   load_photo(path, raw_options)                (100% / ROI detail and export)
  * PSNR of the proxy against the INTER_AREA-reduced full render (display RGB16)
  * SHA-256 of proxy pixels, full pixels and source file (before/after)
  * optional export_photo TIFF / JPEG / rendered Linear DNG decoded-pixel hashes
  * separate-child timing and peak RSS of the proxy decode (--time)
Compare two reports with --compare BASE.json CAND.json. Images are never kept.

usage:
  python benchmarks/raw_preview_parity_product.py run   --studio TREE --raw FILE... --output R.json [--exports] [--time N]
  python benchmarks/raw_preview_parity_product.py compare BASE.json CAND.json --output C.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

PREVIEW = 1560  # tone_relay.desktop.PREVIEW in 2.3.2
VARIANTS = {
    "fp32-default": dict(engine="fp32"),
    "fp32-linear": dict(engine="fp32", method="linear"),
    "fp32-recovery0": dict(engine="fp32", recovery=0.),
    "fp32-recovery1": dict(engine="fp32", recovery=1.),
    "fp32-noise50": dict(engine="fp32", noise=.5),
    "fp32-shadows30": dict(engine="fp32", shadows=.3),
    "fp32-wb3200K": dict(engine="fp32", wb_kelvin=3200),
    "fp32-wb7500K": dict(engine="fp32", wb_kelvin=7500),
    "legacy": dict(engine="legacy"),
}
CHILD = r"""
import json, resource, sys, time
sys.path.insert(0, sys.argv[1])
from tone_relay.imaging import load_photo
from tone_relay.raw_engine import RawOptions
opts = RawOptions(**json.loads(sys.argv[3]))
t = time.perf_counter()
photo = load_photo(sys.argv[2], int(sys.argv[4]), raw_options=opts)
wall = time.perf_counter() - t
# Linux ru_maxrss survives exec and would report the parent's peak; VmHWM is per address space.
try:
    peak = next(int(l.split()[1]) * 1024 for l in open('/proc/self/status') if l.startswith('VmHWM:'))
except OSError:
    r = resource.getrusage(resource.RUSAGE_SELF)
    peak = int(r.ru_maxrss) * (1 if sys.platform == 'darwin' else 1024)
print(json.dumps(dict(wall_s=wall, peak_rss_bytes=peak, shape=list(photo.image.shape))))
"""


def sha_file(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sha_px(a):
    import numpy as np
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def psnr(a, b):
    import numpy as np
    d = a.astype(np.float64) / 65535 - b.astype(np.float64) / 65535
    mse = float(np.mean(d * d))
    return math.inf if mse == 0 else 10 * math.log10(1 / mse)


def run(a):
    sys.path.insert(0, str(a.studio.resolve()))
    import cv2
    import numpy as np
    from tone_relay.imaging import load_photo
    from tone_relay.raw_engine import RawOptions
    head = subprocess.run(["git", "-C", str(a.studio), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(a.studio), "status", "--porcelain", "--", "tone_relay"],
                           capture_output=True, text=True).stdout.strip()
    report = dict(schema=1, studio=str(a.studio), studio_head=head, tone_relay_dirty=bool(dirty),
                  platform=platform.platform(), python=sys.version.split()[0], preview_side=PREVIEW,
                  files=[])
    variants = ({} if a.only_time else
                {k: v for k, v in VARIANTS.items() if not a.variants or k in a.variants})
    for raw in a.raw:
        raw = raw.resolve(strict=True)
        before = sha_file(raw)
        row = dict(file=raw.name, sha256=before, variants={})
        report["files"].append(row)
        for name, kw in variants.items():
            opts = RawOptions(**kw)
            events = []
            proxy = load_photo(raw, PREVIEW, raw_options=opts, progress=lambda *e: events.append(e)).image
            full_photo = load_photo(raw, raw_options=opts)
            full = full_photo.image
            reduced = cv2.resize(full, (proxy.shape[1], proxy.shape[0]), interpolation=cv2.INTER_AREA)
            diag = load_photo(raw, PREVIEW, raw_options=opts).diagnostics
            row["variants"][name] = dict(
                proxy_shape=list(proxy.shape), full_shape=list(full.shape),
                proxy_sha256=sha_px(proxy), full_sha256=sha_px(full),
                psnr_proxy_vs_reduced_full_db=psnr(proxy, reduced),
                proxy_repeat_sha256=sha_px(load_photo(raw, PREVIEW, raw_options=opts).image),
                progress_events=len(events),
                method=getattr(diag, "method", None), fallback=getattr(diag, "fallback", None),
                source_size=list(full_photo.size))
            print(raw.name, name, round(row["variants"][name]["psnr_proxy_vs_reduced_full_db"], 3), flush=True)
            del full, reduced
        if a.exports:
            from tone_relay.exports import Formats, export_photo
            from tone_relay.edit_state import EditSettings
            from tone_relay.color import build_cube
            import tifffile
            from PIL import Image
            with tempfile.TemporaryDirectory() as tmp:
                state = EditSettings(raw=RawOptions(engine="fp32"))
                export_photo(raw, tmp, "x", Formats(tiff=True, jpeg=True, linear_dng=True), build_cube(),
                             state=state)
                out = {}
                for p in sorted(Path(tmp).iterdir()):
                    if p.suffix == ".tif":
                        out["tiff_pixels"] = sha_px(tifffile.imread(p))
                    elif p.suffix == ".jpg":
                        out["jpeg_pixels"] = sha_px(np.asarray(Image.open(p)))
                    elif p.suffix == ".dng":
                        with tifffile.TiffFile(p) as t:
                            out["linear_dng_pixels"] = sha_px(max((pg.asarray() for pg in t.pages),
                                                                  key=lambda x: x.size))
                row["exports_fp32"] = out
        if a.time:
            for name in ("fp32-default", "legacy"):
                runs = []
                for _ in range(a.time):
                    r = subprocess.run([sys.executable, "-c", CHILD, str(a.studio.resolve()), str(raw),
                                        json.dumps(VARIANTS[name]), str(PREVIEW)],
                                       capture_output=True, text=True, check=True,
                                       env=dict(os.environ, OMP_NUM_THREADS="1", QT_QPA_PLATFORM="offscreen"))
                    runs.append(json.loads(r.stdout.strip().splitlines()[-1]))
                row.setdefault("proxy_timing", {})[name] = dict(
                    runs=runs, median_wall_s=statistics.median(x["wall_s"] for x in runs),
                    max_peak_rss_bytes=max(x["peak_rss_bytes"] for x in runs))
        row["sha256_after"] = sha_file(raw)
        if row["sha256_after"] != before:
            raise SystemExit("source RAW changed: " + raw.name)
    with a.output.open("x") as f:
        json.dump(report, f, indent=2, allow_nan=True)


def compare(a):
    base, cand = (json.loads(Path(p).read_text()) for p in (a.base, a.cand))
    out = dict(schema=1, base_head=base["studio_head"], cand_head=cand["studio_head"], files=[], problems=[])
    for b, c in zip(base["files"], cand["files"]):
        assert b["file"] == c["file"] and b["sha256"] == c["sha256"]
        row = dict(file=b["file"], variants={})
        for name, bv in b["variants"].items():
            cv = c["variants"][name]
            entry = dict(full_identical=bv["full_sha256"] == cv["full_sha256"],
                         proxy_identical=bv["proxy_sha256"] == cv["proxy_sha256"],
                         psnr_base=bv["psnr_proxy_vs_reduced_full_db"], psnr_cand=cv["psnr_proxy_vs_reduced_full_db"],
                         cand_repeatable=cv["proxy_sha256"] == cv["proxy_repeat_sha256"],
                         method=(bv["method"], cv["method"]), fallback=(bv["fallback"], cv["fallback"]),
                         progress_events=(bv["progress_events"], cv["progress_events"]))
            row["variants"][name] = entry
            if not entry["full_identical"]:
                out["problems"].append(f"{b['file']} {name}: full render changed")
            if not entry["cand_repeatable"]:
                out["problems"].append(f"{b['file']} {name}: candidate proxy not repeatable")
            if name == "legacy" and not entry["proxy_identical"]:
                out["problems"].append(f"{b['file']}: Legacy proxy changed")
        if "exports_fp32" in b or "exports_fp32" in c:
            row["exports_identical"] = b.get("exports_fp32") == c.get("exports_fp32")
            if not row["exports_identical"]:
                out["problems"].append(f"{b['file']}: export pixels changed")
        if "proxy_timing" in b and "proxy_timing" in c:
            row["proxy_timing"] = {k: dict(base_median_s=b["proxy_timing"][k]["median_wall_s"],
                                           cand_median_s=c["proxy_timing"][k]["median_wall_s"],
                                           base_peak_rss_mib=b["proxy_timing"][k]["max_peak_rss_bytes"] / 2**20,
                                           cand_peak_rss_mib=c["proxy_timing"][k]["max_peak_rss_bytes"] / 2**20)
                                   for k in b["proxy_timing"]}
        out["files"].append(row)
    out["status"] = "fail" if out["problems"] else "pass"
    with a.output.open("x") as f:
        json.dump(out, f, indent=2, allow_nan=True)
    print(out["status"], *out["problems"], sep="\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--studio", type=Path, required=True)
    r.add_argument("--raw", type=Path, nargs="+", required=True)
    r.add_argument("--variants", nargs="*")
    r.add_argument("--exports", action="store_true")
    r.add_argument("--time", type=int, default=0)
    r.add_argument("--only-time", action="store_true", help="skip the pixel checks; timing/RSS children only")
    r.add_argument("--output", type=Path, required=True)
    c = sub.add_parser("compare")
    c.add_argument("base")
    c.add_argument("cand")
    c.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    run(a) if a.cmd == "run" else compare(a)


if __name__ == "__main__":
    main()
