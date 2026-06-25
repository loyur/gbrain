# Wiki 编译故障排查参考

> 从 2026-06-11 wiki-review-notify 投递失败 + 三项阻塞问题排查复盘总结

## 如何读 wiki_compile_router_cron.log

该日志文件位于 `~/.hermes/logs/wiki_compile_router_cron.log`，每段编译输出包含：

- `stdout_tail` — 编译流水线的正常输出（compile plan、[WRITE]、[SKIP]、[INFO] 等）
- `stderr_tail` — **真正的错误信息**（Traceback、WARN、Error）

**关键规则：** 不要只看 stdout 判断成功与否。`[WRITE] hot.md` 成功 ≠ 整个流程成功。stderr 中的 Traceback 才是真实阻塞。

## 已知错误模式

### 1. PermissionError: Operation not permitted

**症状：** `update_hot_index.py` 写入 `index.md` 时抛出 `PermissionError: [Errno 1] Operation not permitted`

**真实根因：** macOS Sequoia 的 `com.apple.provenance` 扩展属性。`_strip_provenance()` 通过 `xattr -d` 移除但对某些文件仍失败。

**诊断命令：**
```bash
ls -l@ ~/.hermes/skills/rainevo/memory/macwiki/finance/index.md  # 看扩展属性
xattr ~/.hermes/skills/rainevo/memory/macwiki/finance/index.md   # 列出所有 xattr
```

**修复：** 三级 fallback — (1) 重试 xattr 3 轮 (2) tmp 文件写入 + os.rename

### 2. llm_empty_output / xunfei baseUrl not set

**症状：** compile plan 中所有 parallel 作业失败，`error: "llm_empty_output"`，`llm_attempts` 显示 `"xunfei baseUrl not set"`，`success_rate: 0.0`

**真实根因：** config.yaml 的 `providers` dict 中缺失 xunfei 条目。rainevo 的 `llm_config.py` 只读 `config["providers"]` dict，不读 `custom_providers` list。

**诊断命令：**
```bash
grep -A5 "xunfei\|xunfei" ~/.hermes/config.yaml | head -10  # 确认是否存在
python3 -c "import yaml; c=yaml.safe_load(open('/Users/loyuruan/.hermes/config.yaml')); print('xunfei' in c.get('providers', {}))"
```

### 3. thesis_check UnicodeDecodeError

**症状：** `[thesis_check] WARN: UnicodeDecodeError: 'utf-8' codec can't decode byte 0xb8 in position N`

**级别：** ⚠️ **警告级，不阻断编译。**

**根因（2026-06-12 修复确认）：** 实际根因是 `thesis_tracker.py` 中 `append_thesis_log()` 读取 `thesis_contradictions.log` 日志文件时遇到非 UTF-8 字节。该日志文件因累加写入大量 JSON 记录，其中某条包含 GBK 编码字符（`超5亿元.md` 中的 `超` 字的 `0xb8` 字节），导致 `path.read_text(encoding="utf-8")` 抛出 UnicodeDecodeError。**不是 compiled 文件本身的问题。**

**修复：** 
- `thesis_tracker.py:L122` — `read_text(encoding="utf-8")` → `read_text(encoding="utf-8", errors="replace")`
- `_shared.py:L115`（`load_markdown`）—— 同加固，作为通用防御
- 6 份已损坏的 `thesis_contradictions.log` 已用 `errors="replace"` 重写修复

### 5. finance_category_unresolved SKIP

**症状：** compile 日志显示 `SKIP: finance/raw/... reason=finance_category_unresolved`，特定 raw 文件持续跳过不编译。

**级别：** ⚠️ 警告级，不阻断编译，但被跳过的文件永不会被编译

**根因（2026-06-12 修复确认）：** `~/.hermes/config/wiki_classification.yaml` 不存在，导致 `ClassificationRules` 初始化时 `_data = {}`。`domain_categories("finance")` 返回 `[]`，任何 category 都回退为 `__pending__`，触发 SKIP。

**诊断：**
```bash
ls -la ~/.hermes/config/wiki_classification.yaml  # 文件是否存在？
python3 -c "from skills.rainevo.wiki_manager.classification import ClassificationRules; c=ClassificationRules(); print(c.domain_categories('finance'))"
# 空列表 = 配置文件缺失
```

**修复：** 创建 `~/.hermes/config/wiki_classification.yaml`，包含：
- 17 个 finance 标准分类（AI算力、行业基本面研究、高端制造……）
- `category_aliases`（如 `AI板块 → AI算力`）
- `source_category_map`（如 `finance_raw → 行业基本面研究`）
- `category_rules.finance`（关键词规则用于 `infer_category`）

### 4. Weixin 限流导致 cron 投递失败

**症状：** cron 执行成功（`last_status: "ok"`）但主公说没收到消息。cron 输出文件在 `~/.hermes/cron/output/<job_id>/` 存在。

**诊断命令：**
```bash
cronjob action=list  # 检查 last_delivery_error 字段
grep "send failed" ~/.hermes/logs/gateway.log | grep "weixin"
```

**典型信息：** `[Weixin] send failed to=o9cq804L: iLink sendmessage rate limited; cooldown active for 30.0s`

## 2026-06-11 事件复盘

| 时间 | 事件 | 备注 |
|---|---|---|
| 22:21 | Wiki 编译-全等级路由 完成 | 产出 2 篇个股分析，hot.md 写入成功 |
| 22:49 | wiki-review-notify 投递 | ❌ Weixin 限流，内容未达主公 |
| 22:49 | 索引更新崩溃（误报） | 实际是 PermissionError + thesis_check 警告的混合 |
| 23:00 | 主公询问未收到通知 | 触发本次排查 |

**教训：** 多个 cron 在相近时间触发容易触发 Weixin 30s cooldown；wiki-review-notify 的「索引更新崩溃」描述混淆了 PermissionError 和 UnicodeDecodeError。