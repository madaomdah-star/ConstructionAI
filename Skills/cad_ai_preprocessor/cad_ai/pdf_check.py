"""PDF validation (QUALITY GATE 7) and visual QA previews.

Each PDF is opened and measured; "the plotter returned" is not evidence.
Checks: exists, opens, page count, page size vs. plan, non-empty content
(rendered ink ratio + vector/text object counts), suspicious pages.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

PT_PER_MM = 72.0 / 25.4
BLANK_INK = 0.0             # no non-white pixels at all
NEARLY_BLANK_INK = 0.0005   # < 0.05 % of pixels carry ink
# The ink test only has to answer "is there anything on this page", so it
# runs on a half-resolution greyscale raster and counts non-white pixels with
# a single C-level bytes.translate.  At 36 dpi a line thinner than ~0.35 mm
# can still vanish, so any page that looks empty is still measured against
# the vector/text object counts before being called blank.
RENDER_DPI_CHECK = 36
RENDER_DPI_FALLBACK = 72     # used only when the fast scan finds no ink
INK_THRESHOLD = 230          # 8-bit grey below this counts as ink
MIN_OBJECTS = 5             # fewer drawn objects than this + no ink => nearly blank
PREVIEW_MAX_PX = 2000


def validate_pdf(path: Path, expected_pages: int = 1,
                 expected_page_mm: tuple[float, float] | None = None,
                 size_tol_mm: float = 1.5) -> dict:
    res: dict = {"path": str(path), "exists": path.is_file(), "opens": False, "checks": [],
                 "suspicious": [], "status": "FAILED"}
    if not res["exists"]:
        res["checks"].append({"name": "exists", "ok": False})
        return res
    res["size_bytes"] = path.stat().st_size
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        res["error"] = f"PDF does not open: {exc!r}"
        return res
    res["opens"] = True
    with doc:
        res["page_count"] = doc.page_count
        res["checks"].append({"name": "page_count", "ok": doc.page_count == expected_pages,
                              "expected": expected_pages, "found": doc.page_count})
        pages = []
        for pg in doc:
            w_mm, h_mm = pg.rect.width / PT_PER_MM, pg.rect.height / PT_PER_MM
            # greyscale is enough here (it is a superset of the RGB test: any
            # pixel that is non-white in colour is non-white in grey)
            pix = pg.get_pixmap(dpi=RENDER_DPI_CHECK, colorspace=pymupdf.csGRAY, alpha=False)
            sm = pix.samples
            npx = pix.width * pix.height
            # bytes.translate deletes every byte in range(1, INK_THRESHOLD):
            # what is left of the image is the ink
            dark = sm.translate(None, bytes(range(1, INK_THRESHOLD)))
            ink = (len(sm) - len(dark)) / max(npx, 1)
            if ink <= BLANK_INK:
                # half-resolution rasterisation can lose hairline strokes
                # entirely, so an "empty" page is re-measured at full
                # resolution before it is called blank
                hix = pg.get_pixmap(dpi=RENDER_DPI_FALLBACK, colorspace=pymupdf.csGRAY, alpha=False)
                hsm = hix.samples
                hdark = hsm.translate(None, bytes(range(1, INK_THRESHOLD)))
                ink = (len(hsm) - len(hdark)) / max(hix.width * hix.height, 1)
            n_draw = len(pg.get_drawings())
            n_text = len(pg.get_text("words"))
            n_img = len(pg.get_images())
            info = {"page": pg.number + 1, "width_mm": round(w_mm, 2), "height_mm": round(h_mm, 2),
                    "ink_ratio": round(ink, 6), "vector_paths": n_draw, "text_words": n_text,
                    "images": n_img}
            if expected_page_mm:
                ew, eh = expected_page_mm
                ok = abs(w_mm - ew) <= size_tol_mm and abs(h_mm - eh) <= size_tol_mm
                info["page_size_ok"] = ok
                res["checks"].append({"name": f"page_{pg.number + 1}_size", "ok": ok,
                                      "expected": [ew, eh], "found": [round(w_mm, 2), round(h_mm, 2)]})
                if not ok:
                    rotated = abs(w_mm - eh) <= size_tol_mm and abs(h_mm - ew) <= size_tol_mm
                    res["suspicious"].append(
                        f"page {pg.number + 1}: UNEXPECTED_PAGE_SIZE {w_mm:.1f}x{h_mm:.1f} mm, expected "
                        f"{ew:.1f}x{eh:.1f} mm" + (" (rotated)" if rotated else ""))
            if ink <= BLANK_INK and n_draw == 0 and n_text == 0 and n_img == 0:
                res["suspicious"].append(f"page {pg.number + 1}: BLANK_PAGE (no ink, no objects)")
            elif ink < NEARLY_BLANK_INK and (n_draw + n_text + n_img) < MIN_OBJECTS:
                res["suspicious"].append(f"page {pg.number + 1}: NEARLY_BLANK_PAGE "
                                         f"(ink {ink:.5%} of page at {RENDER_DPI_CHECK} dpi)")
            res["checks"].append({"name": f"page_{pg.number + 1}_non_empty",
                                  "ok": ink > BLANK_INK or n_draw > 0 or n_text > 0 or n_img > 0})
            pages.append(info)
        res["pages"] = pages
    hard_fail = any(not c["ok"] for c in res["checks"] if c["name"] in ("page_count",)
                    or c["name"].endswith("_non_empty"))
    if hard_fail:
        res["status"] = "FAILED"
    elif res["suspicious"]:
        res["status"] = "REQUIRES_REVIEW"
    else:
        res["status"] = "VERIFIED"
    return res


def render_preview(pdf: Path, png: Path, max_px: int = PREVIEW_MAX_PX) -> dict:
    png.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf) as doc:
        pg = doc[0]
        longest_pt = max(pg.rect.width, pg.rect.height)
        zoom = max_px / longest_pt
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        pix.save(png)
        return {"png": str(png), "width_px": pix.width, "height_px": pix.height}
