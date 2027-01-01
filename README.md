# Book Photo Scanner

`book_scan.py` converts a directory of photographed book pages into a single PDF on your own computer. It offers automatic page-edge detection, perspective correction, dark-border trimming, grayscale contrast enhancement or color retention, long-edge resizing, JPEG compression, and optional two-page spread splitting and local OCR.

All image and OCR processing runs locally. The tool does not upload photos or use third-party cloud or network services. (Installing Python packages with `pip` downloads from your configured package index.)

## Installation

Python 3.10+ is recommended.

```bash
pip install -r requirements.txt
```

For optional OCR (`--ocr`), install RapidOCR as well:

```bash
pip install -r requirements-ocr.txt
```

OCR models bundled with `rapidocr-onnxruntime` are run locally.

## Usage

```bash
python -B book_scan.py photos/book_01 -o out/book_01.pdf
python -B book_scan.py photos/book_01 -o out/book_01.pdf --split-spread --color
python -B book_scan.py photos/book_01 -o out/book_01.pdf --recurse --ocr
```

Supported image extensions (case-insensitive): `.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`, `.tif`, `.tiff`. Files are sorted by natural filename order, comparing digit runs numerically and other text case-insensitively (for example, `1.jpg`, `2.jpg`, `10.jpg`). EXIF orientation is applied when loading images.

### CLI options

| Option | Default | Description |
| --- | --- | --- |
| `input_dir` (positional) | required | Directory containing page photos. Must be writable because `processed/` is created inside it. |
| `-o`, `--output` | `<input_dir_name>.pdf` beside `input_dir` | Output PDF path. Parent directories are created automatically. |
| `--no-crop` | off | Skip page detection, perspective warp, and border trimming. Resizing and JPEG encoding still apply. |
| `--color` | off | Keep RGB color. By default pages are converted to grayscale with CLAHE contrast enhancement. |
| `--max-edge` | `2000` | Maximum long-edge pixel count; images whose long edge exceeds this value are resized proportionally. |
| `--dpi` | `150` | DPI used to convert pixel dimensions into PDF page dimensions (`pt = px * 72 / dpi`). Does not change pixel dimensions. |
| `--split-spread` | off | Split each photo at its horizontal midpoint into left and right halves before crop/resize steps. Each input photo produces two PDF pages. |
| `--ocr` | off | Run local RapidOCR and write `<pdf_stem>_ocr.txt` beside the output PDF, separated by page. Requires `requirements-ocr.txt`. |
| `--recurse` | off | Scan subdirectories recursively. Any path containing a path component named `processed` is excluded. |
| `--keep` | off | Compatibility flag. Processed JPEGs in `processed/` are always kept, whether or not this flag is given. |

## Output and behavior notes

- **PDF**: One page per processed page (or per spread half with `--split-spread`). Images are embedded as JPEG (`quality=82`, optimized).
- **Intermediate directory**: The tool always creates `<input_dir>/processed/` and writes `page_0001.jpg`, `page_0002.jpg`, etc. This directory is **inside the input directory**, not a temporary directory, and is never deleted automatically. Re-running over the same input directory overwrites matching page filenames; stale higher-numbered JPEGs from a previous larger run are not removed. Because `processed/` is created even with `--no-crop`, copy photos to a writable working directory if your source photo directory is read-only.
- **OCR text**: With `--ocr`, `<pdf_stem>_ocr.txt` (UTF-8) is written next to the PDF with headers such as `===== Page 1 (source: 1.jpg) =====`. OCR accuracy depends on font, lighting, focus, and page angle.
- **Crop fallback**: If no plausible bright page quadrilateral is found (area ratio outside 25%–99.5%, minimum side under 50 px, or aspect ratio over 2.8), the photo or spread half is processed uncropped.
- **Console output**: Progress lines are printed during processing, followed by an indented JSON summary on stdout:

  ```json
  {
    "ok": true,
    "pdf": ".../out/book_01.pdf",
    "pages": 3,
    "files": 3,
    "size_mb": 0.42,
    "ocr_txt": null,
    "failed": [],
    "processed_dir": ".../photos/book_01/processed"
  }
  ```

- **Exit codes**:
  - `0`: PDF saved successfully. Individual files that fail to decode are skipped and listed in the JSON `failed` array; `pages` is the actual number of PDF pages written. The process exits `0` even when some files failed to decode.
  - `2`: Input directory does not exist or is not a directory, contains no matching image files, or `--ocr` was requested without `rapidocr-onnxruntime` installed. A plain error message is printed to stderr and no JSON summary is emitted. Argument parser errors also return `2`.
  - Other non-zero codes (typically `1`): Unhandled errors such as an unwritable output path or failure to save the PDF.

## Running tests

The test suite is offline and uses only synthetic images generated in temporary system directories, which are deleted after each test:

```bash
python -B -m unittest discover -s tests -v
```

If `rapidocr-onnxruntime` is installed, an OCR smoke test runs and checks that the `_ocr.txt` file is produced; otherwise that single test is skipped. All non-OCR tests run without skipping.

## Continuous integration

The GitHub Actions workflow is kept at `ci/test.yml` so it can be committed without requiring the `workflow` token scope. To enable CI on GitHub, copy it to `.github/workflows/test.yml` and push that path from an account/token authorized to update workflows. It runs on `ubuntu-latest` after installing `requirements.txt`. Because CI installs only the base requirements, the OCR smoke test is skipped there.

## Responsible use and copyright

Digitize only books that you own or are otherwise legally permitted to copy. Do not distribute or publish copyrighted content without authorization. You are responsible for complying with applicable copyright law and the terms attached to your materials.

## License

MIT License. See [LICENSE](LICENSE). Copyright (c) 2027 kimfirefly.
