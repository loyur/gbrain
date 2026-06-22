# 发现报告 (fxbaogao) CLI — 研报搜索与入库

## 安装

```bash
curl -L -o /tmp/fxbaogao.tar.gz \
  https://github.com/fxbaogao/fxbaogao-cli/releases/latest/download/fxbaogao-darwin-arm64.tar.gz
tar -xzf /tmp/fxbaogao.tar.gz -C /tmp
mv /tmp/fxbaogao-darwin-arm64 ~/.local/bin/fxbaogao
chmod +x ~/.local/bin/fxbaogao
```

> `/usr/local/bin` 需要 sudo；macOS 上用 `~/.local/bin` 更稳。

## 环境变量

`FXBAOGAO_API_KEY` — 必需。已写入 `~/.hermes/.env`。

## 命令一览

```
fxbaogao search <keywords> [--org org1,org2] [--time last1day|last1mon|last3mon|last1year] [--json]
fxbaogao paragraph <reportId> --keyword <keyword> [--json]
fxbaogao pdf-url <reportId> [--json]
fxbaogao download <reportId> [--out file.pdf | --dir dir] [--overwrite] [--json]
```

## API 能力与限制（2026-06-22 实测）

### search
- 按关键词 + 时间窗口筛选，默认时间倒序
- **无"热门排序"参数**，无分页参数
- **空关键词报 auth 错误**（必须传至少 1 个关键词）
- `--json` 模式返回 `{code, data: [...], msg}`，每个条目含 `reportId` / `title` / `orgName` / `pubTimeStr` / URL
- "每日精选研报"是发现报告自己每天出的一篇汇总，`search "每日精选" --time last1day` 可定位

### paragraph
- `--keyword` **必填**，不能传空字符串（空串报 auth 错误）
- 返回匹配段落的原文 + **summary 字段**（结构化 markdown，含核心观点、行业背景、数据、风险提示）
- summary 质量高，可直接作为研报摘要使用
- 不支持拿全文，只能按 keyword 匹配段落

### pdf-url / download
- **不稳定**：部分 reportId 无 PDF（报 "no PDF download URL found"）
- 有 PDF 的报告可正常下载（实测 726KB PDF 成功）
- 不可作为可靠的全量入库通道

## 研报入库 Finance Wiki 方案

### 路径 A（推荐）：paragraph summary 直接入库

1. `search "每日精选" --time last1day` → 获取当日汇总报告 ID
2. `paragraph <id> --keyword "推荐"` → 拿 summary（已是结构化 markdown）
3. 写入 `finance/compiled/市场热点/YYYY-MM-DD-每日精选研报.md`（带 frontmatter）
4. 跑 `finance_manifest.py` 更新索引

**优点：** 零依赖 PDF，summary 质量 high，步骤少，稳定
**缺点：** 只能拿 keyword 匹配段落的摘要，非全文

### 路径 B（按需）：PDF → markdown → 入库

1. 按热门关键词批量 search → 获取 reportId 列表
2. `download <id>` → PDF（跳过无 PDF 的）
3. `pymupdf` 提取全文 → markdown
4. 写入 `finance/raw/` → 编译后入 `finance/compiled/`

**优点：** 全文入库，信息完整
**缺点：** PDF 下载不稳定，转 markdown 质量参差，耗时长

## Pitfalls

1. **CLI 需要 `source ~/.hermes/.env` 或显式 export `FXBAOGAO_API_KEY`**，否则 paragraph/download 等命令报 300011 auth 错误
2. **search 空关键词报 auth 错误**（非真正的 auth 问题，是 API 限制）
3. **reportId 是科学计数法数字**（如 `5.486602e+06`），直接传字符串给 paragraph/download 即可，CLI 内部处理
