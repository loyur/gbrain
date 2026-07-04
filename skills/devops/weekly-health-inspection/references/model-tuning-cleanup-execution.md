# model_tuning/ 磁盘清理执行手册

> 适用于 青龙 或大象直做，基于 `~/.hermes/model_tuning/` 清理的实战经验（2026-07-04）。

## 快速参考

| 指标 | 值 |
|------|-----|
| 清理前 | 131GB |
| 清理后 | 68GB |
| 释放 | ~63GB |
| 耗时 | < 5 分钟 |

## 适用范围

本手册只针对 `~/.hermes/model_tuning/` 目录。该目录是微调实验的产物堆积区，不含运行态依赖，可安全清理。

## 执行步骤

### Step 0: 确认无进行中微调

```bash
# 检查 lock / PID 文件
find ~/.hermes/model_tuning/ -name "*.lock" -o -name "*.pid"

# 检查是否有微调进程
ps aux | grep -iE "finetune|train|lora|qlora" | grep -v grep
```

**注意**：`venvs/*/lib/python*/site-packages/setuptools/_vendor/.lock` 是 setuptools 内部锁，非运行时锁，可忽略。`.pid` 文件如果进程已不存在则安全删除。

### Step 1: 基线测量

```bash
du -sh ~/.hermes/model_tuning/
du -sh ~/.hermes/model_tuning/*/ | sort -rh
```

### Step 2: 删除无保留价值的目录

以下目录全量删除（无中间 checkpoint 要求）：

```bash
rm -rf ~/.hermes/model_tuning/workspace/
rm -rf ~/.hermes/model_tuning/archives/
rm -rf ~/.hermes/model_tuning/venvs/
```

| 目录 | 典型大小 | 内容 |
|------|---------|------|
| workspace/ | ~21GB | 训练工作区中间产物 |
| archives/ | ~1.2GB | 旧的模型/适配器归档 |
| venvs/ | ~1.9GB | Python 虚拟环境（可重建） |

### Step 3: 模型权重精简

`models/` 目录包含两类文件，策略不同：

**GGUF 文件** — 按版本保留：
- 保留最新量化版（如 `Q4_K_M.gguf`，典型 8.4GB）
- 删除原始 bf16/fp16 版（如 `-bf16.gguf`，典型 28GB）

```bash
# 查看所有 GGUF 文件
ls -lhS ~/.hermes/model_tuning/models/*.gguf

# 确认后删除旧版
rm -f ~/.hermes/model_tuning/models/Qwen3-14B-main-l0-v1-bf16.gguf
```

**MLX 4bit 模型目录** — 通常不做止损：
- 这些是部署用的量化模型，不是微调中间产物
- 每个 ~3–15GB 不等，按需决定是否保留
- 新模型或空模型（如 `<100MB`）可安全删除

### Step 4: 删除历史 LoRA 适配器

`adapters/` 目录是历史实验的 LoRA 权重堆积，**全量删除**。

```bash
rm -rf ~/.hermes/model_tuning/adapters/
```

| 典型大小 | ~12GB |
|---------|-------|
| 内容 | 90+ 个实验适配器（2026-05-14 ~ 2026-05-22）|
| 特点 | 命名含模型名、日期、实验变量，无保留价值 |

### Step 5: 清理残留 PID 文件

```bash
rm -f ~/.hermes/model_tuning/logs/*.pid
```

### Step 6: 验证

```bash
du -sh ~/.hermes/model_tuning/
```

## 预期结果

| 目录 | 清理前 | 清理后 |
|------|:-----:|:-----:|
| models/ | 95GB | ~59-68GB（保留 MLX 8-13 个 + Q4 GGUF） |
| workspace/ | 21GB | ✗ |
| adapters/ | 12GB | ✗ |
| venvs/ | 1.9GB | ✗ |
| archives/ | 1.2GB | ✗ |
| tools/ + datasets/ + 其他 | ~250MB | ~250MB |
| **总计** | **131GB** | **~68GB** |

释放约 **63GB**。

## Pitfalls

1. **GGUF bf16 vs Q4_K_M 不是同一个模型的不同版本** — 确认命名后缀和文件大小。bf16 是原始精度（28GB），Q4_K_M 是 4bit 量化版（8.4GB）。两者是可互换的推理格式，保留 Q4 即可。
2. **不要误删 models/ 下的 MLX 目录** — 这些是当前使用的部署模型。只删 GGUF 的旧/大版本。
3. **`du -sh` 命令加后缀** — 看 GGUF 文件大小时用 `ls -lhS`（最大文件排前面），不要依赖 `du -sh` 对目录的统计来判断单文件大小。
4. **venvs/ 有 setuptools lock 文件** — 这是 pip 操作残留，不是运行中进程。确认 `ps aux | grep train` 为空即可安全删除。
5. **做前先看 Brief 限制** — 典型限制：只操作 `model_tuning/` 下文件，不动其他目录、不改 config、不删 .git。
