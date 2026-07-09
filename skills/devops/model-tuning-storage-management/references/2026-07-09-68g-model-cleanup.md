# 2026-07-09: 68G → 13G 模型清理复盘

## 问题
`~/.hermes/model_tuning/models/` 占用 68G，需分析哪些在用、哪些可清理。

## 架构确认
- `~/.hermes/model_tuning` → symlink → `/Volumes/OpenClawModelTuningData/hermes-model-tuning`
- 外接卷路径：`/Volumes/OpenClawModelTuningData/hermes-model-tuning/`

## 模型清单（清理前 68G）

| 模型 | 大小 | 判定 | 依据 |
|------|------|------|------|
| qwen3.6-27B-mlx-4bit | 14G | 清理 | 无引用 |
| Qwen3-14B-main-l0-v1-Q4_K_M.gguf | 8.4G | 清理 | 无引用 |
| Qwen3-14B-mlx-4bit | 7.7G | 清理 | 无引用 |
| Qwen2.5-Coder-14B-Instruct-MLX-4bit | 7.3G | 清理 | 无引用 |
| GLM-4-9B-0414-mlx-4bit | 4.9G | 清理 | 无引用 |
| qwen3.5-9B-zhangjuzheng-v12-fused | 4.7G | 清理 | 无引用（历史角色名） |
| internlm3-8b-instruct-mlx-4bit | 4.6G | 清理 | 无引用 |
| gemma4-e2b-cron | 3.2G | 清理 | cron 评估结束 |
| Qwen3.5-4B-tokenizer | 12M | 清理 | 仅 tokenizer |
| gemma4-e4b-cron | 4K | 清理 | 空 Modelfile |
| **qwen3-8B-mlx-4bit** | **4.3G** | **保留** | eval_8b_heldout_crawler.py DEFAULT_MODEL |
| **qwen3.5-9B-mlx-4bit** | **4.7G** | **保留** | build_main_l0_router_v4_failure_repair.py base_model |
| **gemma-3n-E4B-it-mlx-4bit** | **3.6G** | **保留** | eval_main_l0_router_gate.py DEFAULT_MODEL |

## 脚本引用详情（被引用的模型保留）

```python
# eval_main_l0_router_gate.py
DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL = DEFAULT_WORKDIR / "models" / "gemma-3n-E4B-it-mlx-4bit"

# eval_8b_heldout_crawler.py
DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL = DEFAULT_WORKDIR / "model" / "qwen3-8B-mlx-4bit"  # 注意：是 "model/" 不是 "models/"
DEFAULT_ADAPTER = DEFAULT_WORKDIR / "adapters" / "20260515_8b_crawler_strict_json_v4_smoke34"

# build_main_l0_router_v4_failure_repair.py
"base_model": "qwen3.5-9B-mlx-4bit"

# eval_31b_hard_gate.py - 引用的 gemma-4-31B-mlx-4bit-* 模型已在清理前被删除
DEFAULT_MODEL = DEFAULT_WORKDIR / "models" / "gemma-4-31B-mlx-4bit-official-template-no-thought-20260515"
```

## 回收统计
- 清理前：68G
- 清理后：13G
- 回收：55G

## 清理命令

```bash
MODELS_DIR="/Volumes/OpenClawModelTuningData/hermes-model-tuning/models"

rm -rf "$MODELS_DIR/qwen3.6-27B-mlx-4bit"        # 14G
rm -rf "$MODELS_DIR/Qwen3-14B-main-l0-v1-Q4_K_M.gguf"  # 8.4G
rm -rf "$MODELS_DIR/Qwen3-14B-mlx-4bit"           # 7.7G
rm -rf "$MODELS_DIR/Qwen2.5-Coder-14B-Instruct-MLX-4bit" # 7.3G
rm -rf "$MODELS_DIR/GLM-4-9B-0414-mlx-4bit"       # 4.9G
rm -rf "$MODELS_DIR/qwen3.5-9B-zhangjuzheng-v12-fused" # 4.7G
rm -rf "$MODELS_DIR/internlm3-8b-instruct-mlx-4bit" # 4.6G
rm -rf "$MODELS_DIR/gemma4-e2b-cron"               # 3.2G
rm -rf "$MODELS_DIR/Qwen3.5-4B-tokenizer"          # 12M
rm -rf "$MODELS_DIR/gemma4-e4b-cron"               # 4K
```
