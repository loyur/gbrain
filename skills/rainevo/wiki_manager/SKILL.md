---
name: wiki_manager
description: Wiki Manager module — compilation, indexing, health, path management for Finance Wiki (MacClaw vault).
tags: [wiki, compilation, finance, rainevo]
---

# Wiki Manager Module Note

`skills/rainevo/wiki_manager` is the Wiki compilation and health module for Rainevo.
Wiki maintenance and compilation are also documented in the project `README.md`.

## Obsidian Vault 文件体积与内容约束（2026-06-08）

以下约束适用于所有写入 MacClaw vault 目录（Obsidian 知识库）的操作：

1. **角色 session 日志/transcript/trajectory 不直接入知识库**：必须经脚本（`archive_main_session_logs.py`）或玄武提取、清洗、摘要化后才可写入 AI Wiki。
2. **入 vault 的 compiled 文件体积上限 50KB**：编译产物超过 50KB 时必须拆分为多个子文件，或存到 vault 外目录（如 `~/.hermes/state/wiki-archive/`）。
3. **编译流水线体积门禁**：`compile` 和 `pipeline` 命令在写入 compiled 文件前检查体积，超限自动拆分或拒绝写入并告警。
4. **原因**：大文件导致 Obsidian 白屏（2026-06-08 已发生 quarantine 隔离事件，涉及 2.2MB 的 `半导体行业分析.md`）。
5. **已有超大文件处理**：存量超过 50KB 的 compiled 文件需按优先级逐步拆分或迁移出 vault。

## 编译精准摘取铁律（2026-06-10）

所有 Wiki 编译（个股、板块、专题等）必须遵守以下规则：

1. **精准摘取**：只摘取与编译主题直接相关的段落/数据/观点，不要整篇 raw 照搬。综合性 raw（一篇覆盖多只股票、一篇板块周观点提到多只股票）只提取与目标主题直接关联的部分，无关内容必须过滤掉。
2. **去冗余**：同一数据点不要在投资摘要、财务、增长驱动力等多处反复出现；口径标注（「会议纪要口径」「研报预测口径」等）统一收拢到数据冲突章节。
3. **Frontmatter 精简**：compiled 页面的 provenance/raw_sources 只保留统计信息和关键溯源元数据，不列完整文件路径清单。

违反以上规则的 compiled 页面视为不合格，需重新编译。

## 小作文/段子入库命名规则（2026-06-11 主公纠正）

**按日建文件，不按周聚合。**

- 文件名：`YYYY-MM-DD-小作文.md`（如 `2026-06-11-小作文.md`）
- 路径：`MacClaw/finance/compiled/小作文/YYYY-MM-DD-小作文.md`
- 同日多来源（段子群、公众号、微信文章等）**append 追加**到同一文件，用 `---` 分隔
- 看到"段子""小作文"字眼直接编译入库，不问主公归类
- **旧规则（2026-W{n}.md 按周）已废弃**

## Pipeline Path Reference

- **每日信息汇总编译管线路径审计点**：见 `references/daily-info-pipeline-paths.md`。当需要迁移 compiled 输出目录、修改知识库根路径、或排查编译路径问题时必须参考。覆盖 6+ 硬编码路径文件、3 个 cron job prompt、周六清理脚本。

## Compilation Crash Troubleshooting

### Symptom: "索引更新崩溃" / hot.md 写入失败

当 wiki-review-notify 报告「索引更新崩溃」时，**错误描述可能不准**——需要在实际日志中确认真实根因。

**诊断步骤：**
1. 查 `~/.hermes/logs/wiki_compile_router_cron.log` 的 stderr 段 — `grep -A 10 "stderr_tail"` 或直接看 stderr 中的 Traceback
2. 区分三个可能的不同错误（常被混淆）：
   - **PermissionError [Errno 1]** — `update_hot_index.py` 写入 `index.md` 时被 macOS 安全属性阻止。解决方案见下。
   - **UnicodeDecodeError** — `[thesis_check] WARN` 级别的，来自扫描 compiled 文件时的非 UTF-8 字节。**不阻断编译**，是警告级。
   - **llm_empty_output** — 编译作业因 provider 不可用返回空结果（通常伴随 `xunfei baseUrl not set`）。见 rainevo-core skill 的 provider 配置部分。

### PermissionError: macOS provenance 属性阻止写入

**根因：** macOS Sequoia 的 `com.apple.provenance` 扩展属性阻止 Python 的 `write_text()` 写入某些文件。`update_hot_index.py` 虽有 `_strip_provenance()` 调用 `xattr -d` 移除，但对特定文件（如 `index.md`）仍可能失败。

**修复策略（三级 fallback）：**
1. 重试 `xattr -d com.apple.provenance` 最多 3 次（间隔 0.3s）
2. `xattr` 移除后 lstat 确认 `com.apple.provenance` 已不在 xattr 列表
3. 终极 fallback：先写入 `.tmp` 文件，再用 `os.rename()` 覆盖目标文件（`tmp.write_text()` → `tmp.rename(path)`）

```
写入失败流程图：
  write_text() → PermissionError
    → _strip_provenance(path) [重试3轮]
    → write_text() → 仍 PermissionError?
      → tmp = path.with_suffix(".tmp")
      → tmp.write_text(content)
      → tmp.rename(path)  # 绕过安全属性
```

### Provider 不可用导致编译跳过

如果编译日志显示 `"error": "llm_empty_output"` 且 `"llm_attempts"` 中 provider 返回 `"error": "xunfei baseUrl not set"`：
- 根因不在 wiki_manager 内，而在 config.yaml provider 配置（见 rainevo-core skill）
- 表现：compile plan 中所有 parallel 作业 `failed: 1`，且 `by_provider[xunfei].success_rate: 0.0`
- 积压的 finance-raw 会增加，但编译不会完全挂掉（deepseek 路径仍可用）

### 日志检查要点

- 不要只看 stdout 的 `[WRITE]` / `[SKIP]` — stderr 中的 Traceback 才是真实错误
- `grep -B5 -A15 "Traceback\|Error\|ERROR" ~/.hermes/logs/wiki_compile_router_cron.log`
- 常见假阳性：`[WRITE] hot.md` 成功输出 ≠ `index.md` 也写入成功（可能静默崩溃在后面）

> 详细排查参考：`references/wiki-compile-troubleshooting.md`（含已知错误模式、诊断命令、2026-06-11 复盘）

### Cron 投递失败诊断（2026-06-11）

wiki-review-notify 执行成功但微信未收到通知时：

1. 查 cron job 的 `last_delivery_error` 字段 — `cronjob action=list` 可见
2. 查 gateway 日志：`grep "rate\|send failed\|delivery error" ~/.hermes/logs/gateway.log | tail -20`
3. 常见原因：**iLink 限流**（`iLink sendmessage rate limited; cooldown active for 30.0s`）— 多个 cron 在短时间内密集完成时触发
4. cron output 文件在 `~/.hermes/cron/output/<job_id>/` 下，可手动读取未投递的内容
5. wiki-review-notify 报告内容尤其重要（包含编译产出和阻塞问题汇总），投递失败时需手动转发

## Module Entry Points

```bash
python3 -m skills.rainevo.wiki_manager --help
python3 skills/rainevo/scripts/wiki.py --help
python3 -m skills.rainevo.cli wiki --help
```
