# Book Photo Scanner（书页照片转 PDF）

`book_scan.py` 在本机把目录中的书页照片合并为单个 PDF。功能包括：按文件名自然排序、自动检测书页边缘、透视矫正、去除窄黑边、默认灰度 CLAHE 增强或保留彩色、长边缩放与 JPEG 压缩、可选双页对半切分，以及可选本地 OCR 文本输出。

所有图像与 OCR 处理均在本机完成，不上传照片，也不调用第三方云端或网络服务（使用 `pip` 安装依赖时会从软件包源下载安装包）。

## 安装

建议使用 Python 3.10 及以上版本。

```bash
pip install -r requirements.txt
```

如需使用 `--ocr`，另装 RapidOCR 依赖：

```bash
pip install -r requirements-ocr.txt
```

`rapidocr-onnxruntime` 自带的模型在本机离线推理。

## 基本用法

```bash
python -B book_scan.py photos/book_01 -o out/book_01.pdf
python -B book_scan.py photos/book_01 -o out/book_01.pdf --split-spread --color
python -B book_scan.py photos/book_01 -o out/book_01.pdf --recurse --ocr
```

支持扩展名（不区分大小写）：`.jpg`、`.jpeg`、`.png`、`.webp`、`.bmp`、`.tif`、`.tiff`。文件名按自然顺序排序：数字段按整数比较，其余字符转小写比较（如 `1.jpg`、`2.jpg`、`10.jpg`）。读取照片时会应用 EXIF 方向。

## 参数说明

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `input_dir`（位置参数） | 必填 | 照片目录。必须可写，因为工具会在其中创建 `processed/` 子目录。 |
| `-o`、`--output` | 输入目录旁边的 `<目录名>.pdf` | 输出 PDF 路径，父目录不存在时会自动创建。 |
| `--no-crop` | 关闭 | 不做书页边缘检测、透视矫正和黑边裁切；仍会缩放并编码为 JPEG。 |
| `--color` | 关闭 | 保留 RGB 彩色；默认转灰度并做 CLAHE 对比度增强。 |
| `--max-edge` | `2000` | 处理后长边像素上限，超过时按比例缩小。 |
| `--dpi` | `150` | 用于把像素尺寸换算为 PDF 页面物理尺寸（`pt = px * 72 / dpi`），不改变像素数。 |
| `--split-spread` | 关闭 | 先沿水平中点把每张宽图切为左、右两半，再分别执行后续裁边/缩放，因此每张输入照片产出两页 PDF。 |
| `--ocr` | 关闭 | 使用本地 RapidOCR 识别，并在 PDF 旁生成 `<PDF主文件名>_ocr.txt`。需安装 `requirements-ocr.txt`。 |
| `--recurse` | 关闭 | 递归扫描子目录；路径分量中包含名为 `processed` 的路径会被排除。 |
| `--keep` | 关闭 | 兼容参数；无论是否传入，`processed/` 中的处理后 JPEG 都会保留。 |

## 输出与行为边界

- **PDF**：每个处理单元生成一页；图片以 JPEG（`quality=82`、优化编码）嵌入 PDF。
- **中间目录**：工具**始终在 `<输入目录>/processed/`** 下写入 `page_0001.jpg`、`page_0002.jpg`……，不是写入系统临时目录，也不会自动删除。对同一输入目录重复运行时，同名页文件会被覆盖，但上一次数量更多时遗留的更大编号 JPEG 不会被清理。即使指定了 `--no-crop` 也会创建该目录；若原始照片目录只读，请先复制到可写工作目录再处理。
- **OCR 文本**：加 `--ocr` 时生成与 PDF 同目录的 `<PDF主文件名>_ocr.txt`（UTF-8），每页带形如 `===== Page 1 (source: 1.jpg) =====` 的分隔行。识别准确率取决于字体、光照、对焦与拍摄角度。
- **裁边回退**：若未找到合理的亮页四边形（轮廓面积占比不在 25%～99.5%、短边小于 50 像素或长宽比大于 2.8），则保留当前照片/半张原样继续缩放编码，不视为失败。
- **控制台输出**：stdout 先输出进度行（如 `Progress 3/3 -> 3 pages`），最后输出格式化 JSON 摘要：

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

- **退出码语义**：
  - `0`：PDF 保存成功。单张照片读取失败时会跳过该文件并记入 JSON 的 `failed` 列表，`pages` 为实际写入页数；存在部分文件解码失败时退出码仍为 `0`。
  - `2`：输入目录不存在或不是目录、目录内没有匹配图片，或指定了 `--ocr` 但未安装 `rapidocr-onnxruntime`。此时仅向 stderr 打印普通错误文本，不输出 JSON 摘要；参数解析错误同样返回 `2`。
  - 其他非零退出码（通常为 `1`）：输出路径不可写、PDF 保存失败等未捕获异常。

## 测试

测试完全离线，只在系统临时目录中生成合成图片和 PDF，测试结束自动清理：

```bash
python -B -m unittest discover -s tests -v
```

本机已安装 `rapidocr-onnxruntime` 时会实跑一项 OCR smoke 测试（检查 `_ocr.txt` 生成，不苛求识别文字准确率）；未安装时仅跳过这一项，其余测试不跳过。

## CI 说明

GitHub Actions 配置放在 `ci/test.yml`，以避免直接提交 workflow 文件所需的额外 token 权限。启用 CI 时，把它复制为 `.github/workflows/test.yml` 后推送即可。workflow 在 `ubuntu-latest` 上安装 `requirements.txt` 并执行 `python -B -m unittest discover -s tests`；由于只安装基础依赖，CI 中 OCR 测试会自动跳过。

## 使用与版权提示

请仅数字化你本人合法持有或依法有权复制的书籍，不要传播、公开分发受版权保护的内容。OCR 识别结果仅供个人整理参考，使用者应遵守所在地版权法律及相关授权条款。

## License

MIT License，详见 [LICENSE](LICENSE)。Copyright (c) 2027 kimfirefly。
