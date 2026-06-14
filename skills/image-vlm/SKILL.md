---
name: image-vlm
description: Local image/OCR understanding via llama.cpp Gemma 4 VLM — describe, ocr, classify, video-frame
---

# image-vlm — Local Image/OCR Understanding

Migrated from `skills/localmodel/runtime/image_vlm.py` on 2026-06-14.

Memory 红线路由：`"本地图片走 localmodel image-vlm"` 已更新为 `"本地图片走 skills/image-vlm/"`。

## 触发条件

- 需要本地图片/截图/文档 frame 识别
- 需要 OCR 文字提取
- 需要图片分类或视频抽帧分析

## 运行时

- `runtime`: llama.cpp VLM
- `primary_alias`: hermes-gemma4-e4b
- `fallback_alias`: hermes-gemma4-e4b
- `endpoint`: http://127.0.0.1:18085/v1
- `context_tokens`: 32768

## 用法

### CLI 直接调用

```bash
# Describe an image
python3 skills/image-vlm/cli.py --image photo.png --mode describe

# OCR extraction
python3 skills/image-vlm/cli.py --image scan.jpg --mode ocr

# Classification
python3 skills/image-vlm/cli.py --image screenshot.png --mode classify

# Video frame analysis
python3 skills/image-vlm/cli.py --image frame.png --mode video-frame
```

### Python import (via spec_from_file_location for hyphenated dir)

```python
import importlib.util
from pathlib import Path

_runtime_path = Path("~/.hermes/skills/image-vlm/runtime.py").expanduser()
_spec = importlib.util.spec_from_file_location("image_vlm_runtime", _runtime_path)
_runtime = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_runtime)
result = _runtime.main(["--image", "photo.png", "--mode", "describe"], model_info)
```

## 模式

| mode | 说明 |
|---|---|
| describe | 客观描述图片内容 |
| ocr | 提取图片中文字和数字 |
| classify | 任务相关分类 |
| video-frame | 视频抽帧分析 |

## 约束

- 只读：不写文件
- 不是 agent 主模型
- Task-scoped image/OCR route

## 验证步骤

```bash
# 1. CLI 可用验证
python3 skills/image-vlm/cli.py --image /tmp/test.png --mode describe

# 2. 检查服务在线
curl -s http://127.0.0.1:18085/health
```
