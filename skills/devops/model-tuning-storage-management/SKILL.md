---
name: model-tuning-storage-management
description: 管理 Hermes model_tuning 存储（外接卷上的模型、数据集、LoRA 适配器、评估报告）—— 分析哪些在用、哪些可安全清理，执行清理以释放磁盘空间。
triggers:
  - "model_tuning 占用太大"
  - "清理模型文件"
  - "model_tuning 空间不足"
  - "models/ 目录清理"
  - "模型训练产物归档/清理"
  - "磁盘空间 / 模型存储巡检"
---

# Model Tuning Storage Management

管理 `~/.hermes/model_tuning`（symlink → `/Volumes/OpenClawModelTuningData/hermes-model-tuning`）上的模型训练/蒸馏/评估产物。

## 架构

```
~/.hermes/model_tuning → symlink → /Volumes/OpenClawModelTuningData/hermes-model-tuning/
├── models/         ← 本地下载的 GGUF / MLX 模型权重（清理目标）
├── adapters/       ← LoRA 适配器检查点（训练产出）
├── datasets/       ← SFT 训练数据集 / 偏好数据集
├── distill/        ← 蒸馏产出
├── logs/           ← 训练/评估日志
├── reports/        ← 评估报告（JSON）
├── checkpoints/    ← 训练检查点
├── cache/          ← 临时缓存
├── downloads/      ← 下载中间产物
├── research/       ← 研究笔记
├── run/            ← 运行时状态
└── tools/          ← 训练/评估工具
```

⚠️ **重要**：`~/.hermes/model_tuning` 是 symlink，实际数据在外接卷。清理时操作目标卷上的真实路径。

## 安全清理流程

### 步骤 1：枚举所有模型

```bash
# 列出 models/ 下所有模型及大小
find ~/.hermes/model_tuning/models/ -maxdepth 1 -type d -o -type f | while read d; do
  echo "$(du -sh "$d" 2>/dev/null)"
done | sort -rh

# 记录清理前总量
du -sh ~/.hermes/model_tuning/models/
```

### 步骤 2：检查所有配置引用

```bash
# 全局 config.yaml
cat ~/.hermes/config.yaml

# 所有 profile 配置
cat ~/.hermes/profiles/*/config.yaml

# ollama 已安装模型
ollama list
```

### 步骤 3：检查脚本引用（关键！）

**不要只看配置**。很多模型被 `~/.hermes/scripts/model_distillation/` 下的评估/蒸馏脚本引用为 `DEFAULT_MODEL` 或 `base_model`。

搜索以下模式：

```bash
# 搜索所有引用模型名的脚本（排除自身目录）
grep -rn "models_tuning" ~/.hermes/scripts/ --include="*.py" | grep -v "\.pyc"

# 检查具体模型名是否被引用
grep -rn "qwen3-8B-mlx-4bit\|gemma-3n-E4B\|qwen3.5-9B-mlx-4bit" ~/.hermes/ --include="*.py" --include="*.yaml" --include="*.sh" --include="*.json"
```

**关键差异**：脚本中 `DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")` 实际上解析到同一个外接卷（`model_tuning` symlink 的目标），因此 `models_tuning/models/X` = `model_tuning/models/X`。

### 步骤 4：交叉判定

**保留条件**（至少满足一条）：
1. `~/.hermes/config.yaml` 或 `profiles/*/config.yaml` 中引用了此模型路径
2. ollama list 中有对应 model name（注意：ollama 管理自己独立的模型存储，但 GGUF 源文件可能在 model_tuning 中）
3. `~/.hermes/scripts/model_distillation/*.py` 中有 `DEFAULT_MODEL` 或 `base_model` 指向此模型

**清理条件**（全部满足）：
1. 无 config.yaml / profile 引用
2. 无 ollama 对应（确认不是 GGUF 源文件）
3. 无脚本 DEFAULT_MODEL 引用
4. 评估/蒸馏任务已结束

### 步骤 5：执行清理

```bash
# 逐个删除
rm -rf /Volumes/OpenClawModelTuningData/hermes-model-tuning/models/<model-name>

# 验证
du -sh ~/.hermes/model_tuning/models/
ls -lh ~/.hermes/model_tuning/models/
```

### 步骤 6：门禁（如适用）

如果清理涉及 git 跟踪的内容：

```bash
cd ~/.hermes && bash scripts/review_gate.sh --tier low
```

注意：`model_tuning/` 通常在 `.gitignore` 中（文件路径 `/model_tuning/`），因此清理不涉及 git commit。

## 陷阱

### 1. ⚠️ 脚本 DEFAULT_WORKDIR 路径差异
脚本中使用 `models_tuning`（不带斜杠）而非 `model_tuning`：
```python
DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")  
# 不存在的路径！但实际上指的就是 model_tuning symlink 的目标卷
```
`~/.hermes/models_tuning/` **不存在**，但 `DEFAULT_WORKDIR / "models" / "X"` 最终解析到外接卷上的 `models/X`。不要因为这个路径差就误判。

### 2. ⚠️ Ollama 模型存储位置
`ollama list` 显示的模型存储在 `~/.ollama/models/`，**不在** `model_tuning/` 中。ollama 管理自己的存储。检查 ollama 的目的是确认 GGUF 源文件是否在 model_tuning 中被引用，而不是寻找 ollama 的模型文件。

### 3. ⚠️ 历史角色名 ≠ 当前引用
名称中含 `zhangjuzheng`、`baiqi`、`xiangyu` 等历史角色名的模型文件可能是历史评估产物，不一定是当前引用的。

### 4. ⚠️ review_gate 返回 FAIL 可能不相关
review_gate 审查整个工作树，FAIL 可能来自预存的其他文件问题。判断：
- 如果清理操作本身没有修改代码文件，review_gate FAIL 是不相关的
- 确认方法：`git diff --stat` 查看改动是否只涉及非代码文件

### 5. ⚠️ Modelfile-only 目录
`gemma4-e4b-cron`（4K）只含 Modelfile 没有实际模型权重，可以直接清理。类似这样的空壳目录也是安全清理对象。

## 验证

清理完成后验证：
1. `du -sh ~/.hermes/model_tuning/models/` — 确认已回收空间
2. 关键评估脚本仍能正常运行（如果保留下来的模型被引用）：
   ```bash
   python3 ~/.hermes/scripts/model_distillation/eval_main_l0_router_gate.py --help
   python3 ~/.hermes/scripts/model_distillation/eval_8b_heldout_crawler.py --help
   ```
3. 没有被意外删除的模型正在被 cron 或活动任务引用
