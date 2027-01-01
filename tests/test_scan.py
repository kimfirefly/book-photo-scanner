import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

SCRIPT = Path(__file__).resolve().parents[1] / "book_scan.py"
RAPIDOCR_AVAILABLE = importlib.util.find_spec("rapidocr_onnxruntime") is not None


def make_page(path: Path, size=(900, 1200), page_box=(140, 110, 760, 1090), fill=(245, 242, 235)):
    im = Image.new("RGB", size, (25, 25, 25))
    draw = ImageDraw.Draw(im)
    draw.rectangle(page_box, fill=fill)
    x0, y0, x1, y1 = page_box
    for y in range(y0 + 60, y1 - 40, 45):
        draw.line((x0 + 45, y, x1 - 45, y), fill=(110, 110, 110), width=4)
    im.save(path)


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *map(str, args)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )


def parse_summary(proc: subprocess.CompletedProcess[str]) -> dict:
    pos = proc.stdout.rfind("\n{")
    start = 0 if proc.stdout.startswith("{") else pos + 1
    if start <= 0 and not proc.stdout.startswith("{"):
        raise AssertionError(f"No JSON summary in stdout: {proc.stdout}\n{proc.stderr}")
    summary, _ = json.JSONDecoder().raw_decode(proc.stdout[start:])
    return summary


class BookScanTests(unittest.TestCase):
    def test_crop_and_merge_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            for name in ("001.jpg", "002.jpg", "IMG_3.jpg"):
                make_page(pages / name)
            out_pdf = root / "out.pdf"

            proc = run_cli(pages, "-o", out_pdf, cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF"))
            summary = parse_summary(proc)
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["pages"], 3)
            self.assertEqual(summary["files"], 3)
            self.assertEqual(summary["failed"], [])
            self.assertIsNone(summary["ocr_txt"])

            with pymupdf.open(out_pdf) as doc:
                self.assertEqual(len(doc), 3)
                for page in doc:
                    width_px = page.rect.width * 150.0 / 72.0
                    height_px = page.rect.height * 150.0 / 72.0
                    self.assertLess(width_px, 900)
                    self.assertLess(height_px, 1200)

    def test_natural_filename_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            colors = {"10.jpg": (30, 80, 230), "1.jpg": (220, 40, 40), "2.jpg": (40, 180, 60)}
            for name, rgb in colors.items():
                Image.new("RGB", (600, 800), rgb).save(pages / name)
            out_pdf = root / "ordered.pdf"

            proc = run_cli(pages, "-o", out_pdf, "--color", "--no-crop", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            with pymupdf.open(out_pdf) as doc:
                self.assertEqual(len(doc), 3)
                expected = [(220, 40, 40), (40, 180, 60), (30, 80, 230)]
                for page, want in zip(doc, expected):
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25))
                    i = ((pix.height // 2) * pix.width + (pix.width // 2)) * pix.n
                    got = tuple(pix.samples[i : i + 3])
                    self.assertLess(max(abs(a - b) for a, b in zip(got, want)), 25)

    def test_no_crop_and_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            im = Image.new("RGB", (800, 1100), (25, 25, 25))
            draw = ImageDraw.Draw(im)
            draw.rectangle((180, 200, 620, 880), fill=(220, 35, 45))
            draw.rectangle((260, 760, 540, 960), fill=(30, 70, 225))
            im.save(pages / "1.jpg")
            out_pdf = root / "color.pdf"

            proc = run_cli(pages, "-o", out_pdf, "--no-crop", "--color", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            summary = parse_summary(proc)
            self.assertEqual(summary["pages"], 1)
            with pymupdf.open(out_pdf) as doc:
                self.assertAlmostEqual(doc[0].rect.width * 150.0 / 72.0, 800, delta=1.0)
                self.assertAlmostEqual(doc[0].rect.height * 150.0 / 72.0, 1100, delta=1.0)
            with Image.open(Path(summary["processed_dir"]) / "page_0001.jpg") as saved:
                self.assertEqual(saved.size, (800, 1100))
                r, g, b = saved.convert("RGB").getpixel((300, 400))
                self.assertGreater(r - max(g, b), 120)

    def test_split_spread(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "spreads"
            pages.mkdir()
            for name in ("spread_1.jpg", "spread_2.jpg"):
                im = Image.new("RGB", (1600, 1100), (25, 25, 25))
                draw = ImageDraw.Draw(im)
                for x0 in (80, 860):
                    draw.rectangle((x0, 80, x0 + 660, 1020), fill=(245, 242, 235))
                    for y in range(150, 960, 50):
                        draw.line((x0 + 50, y, x0 + 610, y), fill=(120, 120, 120), width=4)
                im.save(pages / name)
            out_pdf = root / "split.pdf"

            proc = run_cli(pages, "-o", out_pdf, "--split-spread", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            summary = parse_summary(proc)
            self.assertEqual(summary["files"], 2)
            self.assertEqual(summary["pages"], 4)
            with pymupdf.open(out_pdf) as doc:
                self.assertEqual(len(doc), 4)

    def test_missing_and_empty_input_dirs_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_proc = run_cli(root / "missing", "-o", root / "a.pdf", cwd=root)
            self.assertEqual(missing_proc.returncode, 2)
            self.assertTrue(missing_proc.stderr.strip())
            self.assertFalse((root / "a.pdf").exists())

            empty = root / "empty"
            empty.mkdir()
            empty_proc = run_cli(empty, "-o", root / "b.pdf", cwd=root)
            self.assertEqual(empty_proc.returncode, 2)
            self.assertTrue(empty_proc.stderr.strip())
            self.assertFalse((root / "b.pdf").exists())

    @unittest.skipUnless(RAPIDOCR_AVAILABLE, "rapidocr-onnxruntime is not installed")
    def test_ocr_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            pages.mkdir()
            im = Image.new("RGB", (1400, 1000), (255, 255, 255))
            draw = ImageDraw.Draw(im)
            draw.multiline_text((80, 120), "BOOK SCAN 2027\n0123456789\nPAGE ONE", fill=(0, 0, 0), spacing=50)
            im.save(pages / "page_1.jpg")
            out_pdf = root / "ocr_out.pdf"

            proc = run_cli(pages, "-o", out_pdf, "--no-crop", "--ocr", cwd=root)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            summary = parse_summary(proc)
            self.assertEqual(summary["pages"], 1)
            self.assertIsNotNone(summary["ocr_txt"])
            ocr_path = Path(summary["ocr_txt"])
            self.assertEqual(ocr_path, root / "ocr_out_ocr.txt")
            self.assertTrue(ocr_path.is_file())
            self.assertIn("Page 1 (source: page_1.jpg)", ocr_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
