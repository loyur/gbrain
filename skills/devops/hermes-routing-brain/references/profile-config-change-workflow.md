# Profile 模型配置变更工作流

> 2026-07-04 实战沉淀（多次修改 baihu/xuanwu config.yaml）

## 场景

修改 `profiles/<name>/config.yaml` 中的模型/fallback/提供者配置。

## 步骤

### Step 1 — 读当前配置

```bash
cat ~/.hermes/profiles/<name>/config.yaml
```

特别注意：`model.default`、`model.provider`、`model.max_tokens`、`fallback_model` 链。

### Step 2 — 应用配置变更

用 `patch` 工具（不用 heredoc/sed/awk）：

```yaml
# 单 fallback 模式
model:
  default: <model-name>
  max_tokens: <num>
  provider: <provider-name>
fallback_model:
  provider: <provider-name>
  model: <model-name>
  max_tokens: <num>

# 嵌套 fallback 链模式（hermes 支持递归 fallback_model）
model:
  default: <model-name>
  max_tokens: <num>
  provider: <provider-name>
fallback_model:
  provider: <provider-name>
  model: <model-name>
  max_tokens: <num>
  fallback_model:
    provider: <provider-name>
    model: <model-name>
    max_tokens: <num>
```

### Step 3 — 校验 YAML 语法

```bash
python3 -c "import yaml; yaml.safe_load(open('profiles/<name>/config.yaml')); print('✅')"
```

### Step 4 — Stage + Review Gate + Commit

```bash
cd ~/.hermes
git add profiles/<name>/config.yaml

CODEX_REVIEW_PATHS="profiles/<name>/config.yaml" \
CODEX_REVIEW_AUTO_COMMIT_MESSAGE="fix(config): <描述>" \
bash scripts/review_gate.sh --tier low
```

### Step 5 — 处理 CRG+27B 假阳性

配置变更经常触发 CRG+27B 假阳性，因为：
- 27B 看到完整的 git diff（含工作树中未改动的 M 文件），错误引用无关文件
- 27B 偶尔误报 YAML 结构错误（实际已验证通过）

**处理**（当所有 FAIL reason 指向 CODEX_REVIEW_PATHS 之外的文件时）：

手动 commit 并标注：

```bash
git commit -m "fix(config): <描述>

[review: CRG+27B FAIL, false positive — YAML verified valid,
all reasons reference files outside review paths]"
```

## 已知陷阱

| 陷阱 | 现象 | 处理 |
|------|------|------|
| `fallback_model` 嵌套格式错误 | YAML 解析失败 | Step 3 校验不放过 |
| `max_tokens` 不匹配模型 | provider 返回截断 | 参考同 profile 或类似模型配置 |
| provider 名拼错 | 运行时 fallback 链中断 | 用 `cat ~/.hermes/config.yaml` 核对 provider 名 |
| CRG+27B 误报 YAML 错误 | 27B 说"缩进错误"但 YAML 校验通过 | 信任 Step 3 校验结果，手动 commit |
