# 自包含爬虫+编译工作流（不经过 wiki_manager compile）

部分 Wiki 内容由**独立脚本**完成爬取 + LLM 编译，不经过 `wiki_manager compile` 中心管线。识别并正确处理这类脚本是维护整站编译一致性的关键。

## 已知的自包含脚本

| 脚本 | 功能 | raw 路径 | compiled 路径 |
|------|------|---------|-------------|
| `scripts/crawlers/retail_sentiment_a_share.py` | 爬小红书+雪球散户情绪 | `macraw/finance/raw/散户情绪/{date}_{window}.json` | `macwiki/finance/散户情绪/{date}.md` |

## 特征判断

- 脚本有自己的 `RAW_ROOT` 和 `COMPILED_ROOT` 常量
- 脚本内部调用 `compile_with_llm()` 或类似的 LLM 编译函数
- 输出路径直接写 compiled 目录，不走 `_load_prompt()` / `call_with_fallback()` 管线
- cron 调用方式为 `no_agent` 模式（脚本 stdout 直出）

## 维护要点

### 路径对齐（2026-06-24 修复）

这类脚本历史遗留问题：旧路径使用 `macwiki/finance/raw/` 和 `macwiki/finance/compiled/` 两层结构，当前 Dual Vault 布局已改为：

| 旧路径 | 新路径 |
|--------|--------|
| `macwiki/finance/raw/{category}/` | `macraw/finance/raw/{category}/` |
| `macwiki/finance/compiled/{category}/` | `macwiki/finance/{category}/` |

自包含脚本的 `RAW_ROOT` 和 `COMPILED_ROOT` 必须手动同步到新路径，不会自动迁移。

### 编译格式一致性问题

自包含脚本不使用 `prompts/` 系统的 overlay prompt，因此：
- 输出格式可能偏离同目录的其他 compiled 页面
- 不会自动从模板升级中获得格式更新
- 需要手动维护输出格式

## ✅ Frontmatter 合规问题（2026-06-30 修复）

自包含脚本（如 `retail_sentiment_a_share.py`）此前通过 brain page 写入时 frontmatter 不符合 wiki 页面结构标准：

| 违规项 | 修复状态 | 修复值 |
|--------|---------|--------|
| `type: note`（无效类型） | ✅ 已修复 | `type: analysis` |
| 缺 `title` | ✅ 已修复 | `title: "{date} 散户情绪"` |
| 缺 `tags` | ✅ 已修复 | `tags: [散户情绪, retail-sentiment, "{date_tag}"]` |
| 缺 `category` | ✅ 已修复 | `category: 散户情绪` |
| 缺 `provenance` | ✅ 已修复 | `provenance.workflow: self-contained-crawl` |

修复在 `scripts/crawlers/retail_sentiment_a_share.py` 的 `FRONTMATTER_TEMPLATE` 常量中实现，详见该文件行 465-479。

**此后不再自动产生不合规 page。** 每日 cron 生成的页面将带有合规 frontmatter。

### 前沿维护提醒

自包含脚本的 frontmatter 合规问题**不会自动修复**（已经修复的除外）。如果未来修改该脚本的写入逻辑，必须确保 `FRONTMATTER_TEMPLATE` 仍包含合规字段：`type` 为有效值（当前 `analysis`）、`title`/`tags`/`category`/`domain`/`provenance` 必需字段完整。

### Cron 自检

自包含脚本的 cron 通常配为 `no_agent` + `exit 0` 静默成功模式。排障步骤：
1. 检查脚本执行日志：`~/.hermes/logs/cron/no_agent/{job_id}_*.log`
2. 检查 compiled 输出目录是否有当天文件
3. 检查 raw 目录是否有当天的 JSON/数据文件
4. 如果 cron 显示 ok 但无输出，可能是路径不匹配（写到了不存在的旧路径）

## 2026-06-24 修复案例：散户情绪爬虫

**现象**：cron 每日午间/晚间正常执行（exit 0），但 `散户情绪/` compiled 目录始终为空。

**根因**：
1. 脚本 `RAW_ROOT = WIKI_ROOT / "raw/散户情绪"` 指向 `macwiki/finance/raw/散户情绪/`（旧路径，不存在）
2. 脚本 `COMPILED_ROOT = WIKI_ROOT / "compiled/散户情绪"` 指向 `macwiki/finance/compiled/散户情绪/`（旧路径，不存在）
3. `mkdir(parents=True)` 静默创建了空目录，脚本"成功"写入，但实际数据流未接入挂载点
4. `wiki_manager compile` 管线只扫 `*.md`，不扫 `*.json`，不会发现旧路径的 data

**修复**（commit `172585f9`）：
```python
# Before:
WIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"
RAW_ROOT = WIKI_ROOT / "raw/散户情绪"
COMPILED_ROOT = WIKI_ROOT / "compiled/散户情绪"

# After:
MACRAW_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macraw"
MACWIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"
RAW_ROOT = MACRAW_ROOT / "finance/raw/散户情绪"
COMPILED_ROOT = MACWIKI_ROOT / "散户情绪"
```

**验证**：手动运行 `python3 scripts/crawlers/retail_sentiment_a_share.py --window evening` 应输出：
```json
{"ok": true, "raw_path": "...macraw/...json", "compiled_path": "...macwiki/finance/散户情绪/2026-06-24.md", "llm_ok": true}
```
