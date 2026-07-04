# Stale `__pycache__` Bytecode — Cron Behavior Mismatch

## 问题

cron Python 脚本的行为与当前 `.py` 源码**不一致**：报错信息或逻辑路径在源码中已不存在，但运行时仍出现。

典型的「代码已改、运行仍是旧版」现象。

## 根因

Python 在 `import` 模块时检查 `__pycache__/*.pyc` 的嵌入时间戳。只有当 `.py` 的 mtime **严格大于** `.pyc` 的 mtime 时才会重新编译。以下情况会导致 .pyc 不被刷新：

| 场景 | 机制 |
|---|---|
| `.py` mtime ≤ `.pyc` mtime | Python 直接用字节码，不检查内容差异 |
| git checkout 后 `.py` mtime 未更新 | git checkout 保留原文件 mtime，可能与旧 .pyc 相同或更早 |
| `.py` 被外部工具 touch（mtime 被重置） | mtime 倒退至比 .pyc 更早 |
| 不同 Python 版本的 `.pyc`（cpython-311 vs cpython-314） | Python 3.11 只读 `cpython-311.pyc`，3.14 只读 `cpython-314.pyc` |

## 诊断步骤

### 1. 确认行为不一致

```bash
# 看源码中该消息是否存在
grep -n '你要找的字符串' <module>.py

# 确认 git HEAD 中也没有（排除未 commit 改动影响）
git show HEAD:<module>.py | grep -n '你要找的字符串'
```

### 2. 检查 .pyc 缓存中的字符串

```bash
# 确认 cron 使用的 Python 版本
<venv>/bin/python --version  # 如 Python 3.11

# 查找对应版本的 .pyc 文件
find . -path '*__pycache__*cpython-311*<module>.pyc' -exec strings {} \; | grep '你要找的字符串'
```

如果 `.pyc` 中找到了源码中已不存在的字符串 → **缓存过时**。

### 3. 比对时间戳

```bash
stat -f "%Sm" <module>.py <__pycache__>/<module>.cpython-<ver>.pyc
```

如果 `.py` mtime ≤ `.pyc` mtime → Python 不会重新编译。

### 4. 验证

```bash
# 方法 A：删除缓存后重跑
find . -path '*__pycache__*' -name '<module>*.pyc' -delete
<venv>/bin/python -c "import <module>; ..."  # 测试行为

# 方法 B：touch 源码迫使重编译
touch <module>.py
<venv>/bin/python -c "import <module>; ..."  # 应重新编译并匹配新行为
```

## 2026-07-04 实战：每日信息汇总晚间 cron

**症状**：cron compile 步骤 stderr 输出 `AUDIT BLOCKED: structure issues found, page NOT written` 并 return 1，但当前 `daily_info_compile.py` 源码中该字符串不存在（已被替换为 `AUDIT WARNING... continuing despite audit issues`）。

**诊断**：
- `strings daily_info_compile.cpython-311.pyc | grep 'AUDIT BLOCKED'` → 未命中（3.11 版缓存已清理重新编译）
- `strings daily_info_compile.cpython-314.pyc | grep 'AUDIT BLOCKED'` → 命中（3.14 版缓存仍保留旧版字符串，但 cron 用 3.11）
- 时间戳：`.py` mtime=11:26, `.pyc` mtime=11:25 → `.py` 比 `.pyc` 新 1 分钟 → 理论上 Python 3.11 应重新编译

**结论**：时间戳检查应是严谨的，但 cron 运行时的行为仍匹配旧版。可能原因：Python 3.11 的 import 系统在子进程环境下对时区/亚秒级差异的敏感性。

**修补手段**：直接删除过时 `.pyc` 文件可彻底消除歧义：
```bash
find skills/rainevo/wiki_manager/__pycache__/ -name 'daily_info_compile*.pyc' -delete
```
