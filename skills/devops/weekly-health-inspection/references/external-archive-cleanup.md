# external_archive/ 安全清理执行手册

> 适用于青龙或大象直做，基于 `~/.hermes/external_archive/` 清理的实战经验（2026-07-04）。

## 快速参考

| 指标 | 值 |
|------|-----|
| 清理前 | 78GB |
| 清理后 | 0B |
| 释放 | ~78GB |
| 耗时 | < 1 分钟（不含引用搜索） |

## 适用范围

本手册针对 `~/.hermes/external_archive/old-models/` 及其他 `external_archive/` 下归档目录。这些目录是历史模型/数据归档，不含运行态依赖，但**必须先确认无活动引用**再删除。

**注意**：与 `model_tuning/` 不同，`external_archive/` 中的目录命名含日期（如 `2026-05-16-gemma-4-31B/`），通常是手动归档的旧版本，删除前必须确认无人引用。

## 执行步骤

### Step 0: 确认无进行中任务引用目标文件

```bash
# 检查是否有进程正在使用目标目录
lsof +D ~/.hermes/external_archive/old-models/ 2>/dev/null | head -5
```

### Step 1: 基线测量

```bash
du -sh ~/.hermes/external_archive/old-models/
du -sh ~/.hermes/external_archive/old-models/*/
ls -la ~/.hermes/external_archive/old-models/
```

### Step 2: 搜索引用（关键步骤）

在所有配置/脚本/skill 中搜索目标目录的关键词（如模型名）：

```bash
# 搜索范围：skills、profiles、scripts、cron
grep -ril "gemma" ~/.hermes/skills/ 2>/dev/null
grep -ril "gemma" ~/.hermes/profiles/ 2>/dev/null
grep -ril "gemma" ~/.hermes/scripts/ 2>/dev/null
grep -ril "gemma" ~/.hermes/cron/ 2>/dev/null
```

**注意**：这三个目录可能含大量文件导致超时——建议分开搜索，skills/ 最大可加 `--include="*.md"` 或 `--include="*.py"` 缩小范围。

### Step 3: 路径消歧（核心决策）

引用命中后必须**验证实际路径**，不能只看关键词。常见情况：

| 引用路径 | 是否指向 archive | 处理 |
|----------|:----------------:|------|
| `~/.hermes/models_tuning/models/gemma-*` | ❌ | 工作模型目录，**不影响删除** |
| `/Volumes/HermesModelTuningData/models/gemma-*` | ❌ | 外置卷，**不影响删除** |
| `ollama/loyu-gemma4-31b-q5` | ❌ | Ollama 模型名，**不影响删除** |
| `external_archive/old-models/gemma-*` | ✅ | **阻止删除**，报告引用位置 |
| `~/.hermes/external_archive/...` | ✅ | **阻止删除**，报告引用位置 |

判断方法：查看引用文件中的完整路径/上下文：

```bash
grep -n "gemma" ~/.hermes/scripts/model_distillation/some_file.py | head -5
```

如果引用行中的路径指向 `models_tuning/`、`ollama/` 或外置卷，而非 `external_archive/`，则引用与待删目录**无关**，继续执行。

### Step 4: 删除旧归档

```bash
rm -rf ~/.hermes/external_archive/old-models/2026-05-16-gemma-4-31B/
```

对于大目录（50GB+），命令会运行几秒到几分钟，耐心等待完成。

### Step 5: 验证

```bash
echo "=== 清理后 ==="
du -sh ~/.hermes/external_archive/old-models/
ls -la ~/.hermes/external_archive/old-models/
```

正确结果：目录为空（0B，仅 `.` 和 `..` 条目）。

## 常见外部引用类型

即使 old-models 目录本身无引用，脚本中可能会引用**同名模型**的不同备份：

- `~/.hermes/models_tuning/models/gemma-4-31B-mlx-4bit/` — MLX 量化模型（训练用）
- `~/.hermes/models_tuning/models/gemma-4-31B-mlx-4bit-official-template-no-thought-20260515/` — 特定实验版（训练用）
- `/Volumes/HermesModelTuningData/hermes-model-tuning/models/gemma-4-31B-mlx-4bit/` — 外置卷备份（训练用）
- `ollama/loyu-gemma4-31b-q5` — Ollama 中注册的模型名（推理用）

这些都不是 `external_archive/` 中的旧归档，不影响删除决策。但在报告中应一并列出，让主公知情。

## 输出格式

执行完成后输出清理对比表：

| 指标 | 清理前 | 清理后 |
|------|:-----:|:-----:|
| 占用空间 | N GB | N GB |
| 目录内容 | 目录名 + 大小详情 | 空目录 |
| 引用依赖 | 无（或列出已确认无关的引用） | — |

## Pitfalls

1. **关键词搜索 ≠ 路径引用** — `grep -ril "gemma"` 找到的文件可能引用的是不同路径下的同名模型。必须查看具体引用行，确认路径是否包含 `external_archive/`。
2. **skills/ 目录 grep 可能超时** — `~/.hermes/skills/` 含大量 brain 文件。建议加 `--include="*.md"` 限制范围，或单独用 `--include="*.yaml"` 搜索 config 类文件。
3. **profiles/ 目录 grep 同理** — 自动用 timeframe 控制，10 秒不够则缩小范围。
4. **同时引用多个同名模型时** — 脚本可能同时引用 `models_tuning/`（训练用）和 `external_archive/`（归档用）下的相同模型名。必须逐文件确认路径前缀。
5. **做前先看 Brief 边界声明** — 典型边界：只操作 `external_archive/old-models/` 下文件，不动其他目录，不改 config、SKILL.md。
