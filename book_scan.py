#!/usr/bin/env python3
"""Convert photographed book pages into a PDF with optional local OCR.

Pipeline: natural filename sort -> optional spread split -> automatic page
detection and perspective warp -> grayscale/color enhancement -> JPEG compression
-> PDF, with optional OCR text saved beside the PDF.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


class InputError(Exception):
    """Invalid input directory or missing optional OCR dependency."""


def natural_key(p: Path) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return np.array(im)


def order_points(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype="float32").reshape(-1, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(d)]
    bl = pts[np.argmax(d)]
    return np.array([tl, tr, br, bl], dtype="float32")


def find_page_quad(bgr: np.ndarray) -> np.ndarray | None:
    """Find the brightest page quadrilateral; return None if none is plausible."""
    h, w = bgr.shape[:2]
    scale = 1000.0 / max(h, w)
    small = cv2.resize(bgr, (int(w * scale), int(h * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
    th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    area_ratio = cv2.contourArea(c) / float(small.shape[0] * small.shape[1])
    if area_ratio < 0.25 or area_ratio > 0.995:
        return None
    peri = cv2.arcLength(c, True)
    approx = cv2.approxPolyDP(c, 0.02 * peri, True)
    if len(approx) == 4:
        box = approx.reshape(4, 2).astype("float32")
    else:
        rect = cv2.minAreaRect(c)
        box = cv2.boxPoints(rect)
    box = order_points(box / scale)
    tl, tr, br, bl = box
    wd = max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl))
    ht = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    if min(wd, ht) < 50:
        return None
    ratio = max(wd, ht) / max(1.0, min(wd, ht))
    if ratio > 2.8:
        return None
    return box


def warp_quad(bgr: np.ndarray, box: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = box
    wd = max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl))
    ht = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    dw, dh = int(round(wd)), int(round(ht))
    dst = np.array([[0, 0], [dw - 1, 0], [dw - 1, dh - 1], [0, dh - 1]], dtype="float32")
    m = cv2.getPerspectiveTransform(box.astype("float32"), dst)
    return cv2.warpPerspective(bgr, m, (dw, dh), flags=cv2.INTER_AREA)


def trim_dark_border(bgr: np.ndarray, frac: float = 0.008) -> np.ndarray:
    h, w = bgr.shape[:2]
    dx, dy = int(w * frac), int(h * frac)
    if w - 2 * dx < 50 or h - 2 * dy < 50:
        return bgr
    return bgr[dy : h - dy, dx : w - dx]


def enhance_and_resize(bgr: np.ndarray, color: bool, max_edge: int) -> Image.Image:
    if color:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
    else:
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        g = clahe.apply(g)
        pil = Image.fromarray(g)
    w, h = pil.size
    if max(w, h) > max_edge:
        r = max_edge / float(max(w, h))
        pil = pil.resize((max(1, round(w * r)), max(1, round(h * r))), Image.LANCZOS)
    return pil


def split_spread_halves(bgr: np.ndarray) -> list[np.ndarray]:
    """Split a spread at the horizontal midpoint into left and right halves."""
    h, w = bgr.shape[:2]
    mid = w // 2
    return [bgr[:, :mid], bgr[:, mid:]]


def ocr_page(engine, img_path: Path) -> str:
    res, _ = engine(str(img_path))
    if not res:
        return ""
    return "\n".join(str(item[1]) for item in res)


def run(
    input_dir: str | Path,
    output: str | Path | None = None,
    *,
    no_crop: bool = False,
    color: bool = False,
    max_edge: int = 2000,
    dpi: int = 150,
    split_spread: bool = False,
    ocr: bool = False,
    recurse: bool = False,
    keep: bool = False,
) -> dict:
    """Process a directory of page photos and return the summary dictionary.

    Intermediate JPEGs are always written to and kept in <input_dir>/processed/;
    the keep argument is accepted for CLI compatibility.
    """
    in_dir = Path(input_dir).expanduser().resolve()
    if not in_dir.is_dir():
        raise InputError(f"Input directory not found: {in_dir}")
    pattern = "**/*" if recurse else "*"
    files = sorted(
        [
            p
            for p in in_dir.glob(pattern)
            if p.is_file() and p.suffix.lower() in IMG_EXT and "processed" not in p.parts
        ],
        key=natural_key,
    )
    if not files:
        raise InputError("No images found (jpg/jpeg/png/webp/bmp/tif/tiff)")

    out_pdf = (
        Path(output).expanduser().resolve()
        if output
        else in_dir.parent / (in_dir.name + ".pdf")
    )
    proc_dir = in_dir / "processed"
    proc_dir.mkdir(exist_ok=True)

    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    engine = None
    if ocr:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise InputError(
                "OCR requires rapidocr-onnxruntime; install requirements-ocr.txt"
            ) from exc
        engine = RapidOCR()

    doc = fitz.open()
    ocr_lines: list[str] = []
    page_no = 0
    failed: list[str] = []

    for idx, f in enumerate(files, 1):
        try:
            rgb = load_rgb(f)
        except Exception as e:  # noqa: BLE001
            failed.append(f"{f.name}: {e}")
            continue
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        pages_bgr = [bgr]
        if split_spread:
            pages_bgr = split_spread_halves(bgr)
        for sub in pages_bgr:
            if not no_crop:
                box = find_page_quad(sub)
                if box is not None:
                    sub = warp_quad(sub, box)
                    sub = trim_dark_border(sub)
            pil = enhance_and_resize(sub, color, max_edge)
            page_no += 1
            jpg_path = proc_dir / f"page_{page_no:04d}.jpg"
            pil.save(jpg_path, "JPEG", quality=82, optimize=True, progressive=False)
            w, h = pil.size
            wpt, hpt = w * 72.0 / dpi, h * 72.0 / dpi
            page = doc.new_page(width=wpt, height=hpt)
            page.insert_image(page.rect, filename=str(jpg_path))
            if engine is not None:
                txt = ocr_page(engine, jpg_path)
                ocr_lines.append(f"\n===== Page {page_no} (source: {f.name}) =====\n{txt}")
        if idx % 10 == 0 or idx == len(files):
            print(f"Progress {idx}/{len(files)} -> {page_no} pages", flush=True)

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_pdf), deflate=True, garbage=3)
    doc.close()

    ocr_path = None
    if ocr:
        ocr_path = out_pdf.with_name(out_pdf.stem + "_ocr.txt")
        ocr_path.write_text("\n".join(ocr_lines), encoding="utf-8", newline="\n")

    return {
        "ok": True,
        "pdf": str(out_pdf),
        "pages": page_no,
        "files": len(files),
        "size_mb": round(out_pdf.stat().st_size / 1048576, 2),
        "ocr_txt": str(ocr_path) if ocr_path else None,
        "failed": failed,
        "processed_dir": str(proc_dir),
    }


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Convert photographed book pages to PDF (local processing, optional OCR)."
    )
    ap.add_argument("input_dir", help="Directory containing page photos")
    ap.add_argument(
        "-o",
        "--output",
        help="Output PDF path (default: <input_dir_name>.pdf beside the input directory)",
    )
    ap.add_argument("--no-crop", action="store_true", help="Skip page detection and perspective warp")
    ap.add_argument("--color", action="store_true", help="Keep RGB color (default: grayscale with CLAHE)")
    ap.add_argument("--max-edge", type=int, default=2000, help="Maximum output long-edge pixels (default: 2000)")
    ap.add_argument("--dpi", type=int, default=150, help="DPI used for PDF page dimensions (default: 150)")
    ap.add_argument("--split-spread", action="store_true", help="Split each photo at the horizontal midpoint before processing")
    ap.add_argument("--ocr", action="store_true", help="Run local RapidOCR and write <pdf_stem>_ocr.txt")
    ap.add_argument("--recurse", action="store_true", help="Also scan subdirectories (paths containing 'processed' are skipped)")
    ap.add_argument("--keep", action="store_true", help="Compatibility flag; processed/ JPEGs are always kept")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = run(
            args.input_dir,
            output=args.output,
            no_crop=args.no_crop,
            color=args.color,
            max_edge=args.max_edge,
            dpi=args.dpi,
            split_spread=args.split_spread,
            ocr=args.ocr,
            recurse=args.recurse,
            keep=args.keep,
        )
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
