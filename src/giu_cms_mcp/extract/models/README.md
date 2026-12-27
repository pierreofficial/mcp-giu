# OCR models

The models `extract/ocr.py` reads text with: PP-OCRv6, "det" finds the lines of text and "rec" reads them. The small ones are for scanned pages and the tiny ones for pictures ([D07](../../../../docs/tdr/D07-hybrid-file-reading-libreoffice.md)).

- **Made by:** PaddlePaddle ([PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)), Copyright (c) 2016 PaddlePaddle Authors.
- **Converted to ONNX by:** RapidAI ([RapidOCR](https://github.com/RapidAI/RapidOCR)), Copyright (c) 2021 RapidAI.
- **Licence:** Apache License 2.0, in [`LICENSE`](LICENSE). Neither project has a `NOTICE` file.
- **Changes:** none. The files are byte for byte the ones from RapidOCR v3.10.0 on ModelScope.

| File | Size | Source |
|---|---|---|
| `PP-OCRv6_det_small.onnx` | 9.9 MB | [ModelScope](https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/det/PP-OCRv6_det_small.onnx) |
| `PP-OCRv6_rec_small.onnx` | 21.2 MB | [ModelScope](https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx) |
| `PP-OCRv6_det_tiny.onnx` | 1.8 MB | [ModelScope](https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/det/PP-OCRv6_det_tiny.onnx) |
| `PP-OCRv6_rec_tiny.onnx` | 4.5 MB | [ModelScope](https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/rec/PP-OCRv6_rec_tiny.onnx) |

Their SHA-256 are in [`ocr_models.py`](../ocr_models.py), the same as in RapidOCR's own list (`python/rapidocr/default_models.yaml`, v3.10.0). To replace a model, change the file and its hash together.
