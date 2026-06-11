# skill_lint.py 使用说明

## 概览

skill_lint.py 是 SKILL.md 的门禁检查脚本，对应 SKILL.md 规范 v1 的 Phase 3（门禁落地）。

## 检查项目

| 代码 | 级别 | 说明 |
|------|------|------|
| TOO_MANY_LINES | error | 行数超过上限（默认 500） |
| TOO_MANY_TOKENS | warn | 估算 token 数超过上限（默认 5000） |
| MISSING_DESCRIPTION | error | description 字段为空或缺失 |
| DESCRIPTION_TOO_LONG | warn | description 超过上限（默认 300 字符） |
| SENSITIVE_KEYWORD | error | 英文敏感词（api_key / secret / token / password 等） |
| SENSITIVE_KEYWORD_CN | error | 中文敏感词（账户 / 账号 / 密码 / 密钥 等） |
| SENSITIVE_NETWORK | warn | 内网地址或端口（127.0.0.1:N / http://host:port） |
| UNINDEXED_SUBDIR | warn | 存在 references/ 或 modules/ 但 description 未索引 |
| LONG_CODE_BLOCK | warn | 代码块行数超过上限（默认 20 行） |
| CHANGELOG_POLLUTION | warn | 主文件前 30 行出现 changelog 段落 |

## 安装依赖

无外部依赖（纯 Python 标准库）。

## 命令行用法

```bash
# 检查单个文件
python scripts/skill_lint.py check skills/dxwx/SKILL.md

# 检查整个目录（递归）
python scripts/skill_lint.py check skills/

# 检查多个目标
python scripts/skill_lint.py check skills/dxwx skills/rainevo skills/dayinxisheng

# JSON 输出（适合程序消费）
python scripts/skill_lint.py check skills/ --json

# 严格模式（warn 也视为 error，CI 推荐）
python scripts/skill_lint.py check . --strict

# 阈值调整
python scripts/skill_lint.py check . --max-lines 800 --max-tokens 8000

# 内部技能放行（不对 127.0.0.1:N 报 warn）
python scripts/skill_lint.py check skills/ --allow-127
```

## 退出码

| 退出码 | 含义 |
|--------|------|
| 0 | 所有文件通过检查 |
| 1 | 至少一个文件有 error 或（在 --strict 下）有 warn |

## 集成示例

### Git pre-commit hook

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: skill-lint
        name: SKILL.md Lint
        entry: python scripts/skill_lint.py check .
        language: system
        pass_filenames: false
        files: SKILL\.md$
        stages: [pre-commit]
```

### GitHub Actions CI

```yaml
# .github/workflows/skill-lint.yml
name: SKILL.md Lint

on:
  pull_request:
    paths:
      - 'skills/**/SKILL.md'
      - 'scripts/skill_lint.py'
  push:
    branches: [main]
    paths:
      - 'skills/**/SKILL.md'
      - 'scripts/skill_lint.py'

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - name: Run skill_lint
        run: python scripts/skill_lint.py check . --strict --json | tee lint_result.json
      - name: Upload report on failure
        if: failure()
        uses: actions/upload-artifact@v4
        with:
          name: skill-lint-report
          path: lint_result.json
```

### Makefile 集成

```makefile
.PHONY: lint-skill
lint-skill:
	@python scripts/skill_lint.py check . --strict
```

## 阈值参考

| 指标 | 软上限（warn） | 硬上限（error） |
|------|---------------|----------------|
| 行数 | 400 | 500 |
| 估算 token | 4000 | 5000 |
| description 长度 | 250 字符 | 300 字符 |
| 代码块行数 | 15 行 | 20 行 |

> 注：估算 token 按中文 2 char / token、英文 4 char / token 粗估；精确值需 tiktoken 等库。
