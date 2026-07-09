---
name: ingest
description: Route content to specialized ingestion skills. Detects input type and delegates.
triggers:
  - "ingest this"
  - "save this to brain"
  - "process this meeting"
tools:
  - search
  - get_page
  - put_page
  - add_link
  - add_timeline_entry
  - sync_brain
mutating: true
writes_pages: true
writes_to:
  - people/
  - companies/
  - concepts/
  - meetings/
  - sources/
requires:
  - "skill:idea-ingest"
  - "skill:media-ingest"
  - "skill:meeting-ingestion"
  - "skill:voice-note-ingest"
  - "skill:archive-crawler"
  - "tool:search"
  - "tool:get_page"
  - "tool:put_page"
  - "tool:add_link"
  - "tool:sync_brain"
  - "service:gbrain"
ensures:
  - "data:brain-pages"
  - "state:wiki-compiled-page"
  - "data:memory-l1-index"
---

# Ingest Skill

Ingest meetings, articles, media, documents, and conversations into the brain.

> **Filing rule:** Read `skills/_brain-filing-rules.md` before creating any new page.

## Contract

- Every fact written to a brain page carries an inline `[Source: ...]` citation with date and provenance.
- Every entity mention creates a back-link from the entity's page to the page mentioning them (Iron Law).
- Raw sources are preserved for provenance via `gbrain files upload-raw` with automatic size routing.
- State sections are rewritten with current best understanding, never appended to.
- Entity detection fires on every inbound message; notable entities get pages or updates.

> **Convention:** See `skills/conventions/quality.md` for Iron Law back-linking.

Every mention of a person or company with a brain page MUST create a back-link
FROM that entity's page TO the page mentioning them. An unlinked mention is a
broken brain. See `skills/_brain-filing-rules.md` for format.

## Citation Requirements (MANDATORY)

Every fact written to a brain page must carry an inline `[Source: ...]` citation.

- **User's statements:** `[Source: User, {context}, YYYY-MM-DD]`
- **Meeting data:** `[Source: Meeting "{title}", YYYY-MM-DD]`
- **Email/message:** `[Source: email from {name} re: {subject}, YYYY-MM-DD]`
- **Web content:** `[Source: {publication}, {URL}, YYYY-MM-DD]`
- **Social media:** `[Source: X/@handle, YYYY-MM-DD](URL)` (include link)
- **Synthesis:** `[Source: compiled from {sources}]`

## Phases

> **Router note:** This skill is a router. For specialized ingestion, see: idea-ingest, media-ingest, meeting-ingestion.

1. **Parse the source.** Extract people, companies, dates, and events from the input.
2. **For each entity mentioned:**
   - Read the entity's page from gbrain to check if it exists
   - If exists: update compiled_truth (rewrite State section with new info, don't append)
   - If new: check notability gate, then store the page in gbrain with the appropriate type and slug
3. **Append to timeline.** Add a timeline entry in gbrain for each event, with date, summary, and source citation.
4. **Create cross-reference links.** Link entities in gbrain for every entity pair mentioned together, using the appropriate relationship type.
5. **Back-link all entities.** Update EVERY mentioned entity's page with a back-link to this page (Iron Law).
6. **Timeline merge.** The same event appears on ALL mentioned entities' timelines. If Alice met Bob at Acme Corp, the event goes on Alice's page, Bob's page, and Acme Corp's page.

## Entity Detection on Every Message

Production agents should detect entity mentions on EVERY inbound message. This is
the signal detection loop that makes the brain compound over time.

### Protocol

1. **Scan the message** for entity mentions: people, companies, concepts, original
   thinking. Fire on every message (no exceptions unless purely operational).
2. **For each entity detected:**
   - `gbrain search "name"` -- does a page already exist?
   - **If yes:** load context with `gbrain get <slug>`. Use the compiled truth to
     inform your response. Update the page if the message contains new information.
   - **If no:** assess notability (see `skills/_brain-filing-rules.md`). If the entity
     is worth tracking, create a new page with `gbrain put <type/slug>` and populate
     with what you know.
3. **After creating or updating pages:** sync to gbrain:
   ```bash
   gbrain sync --no-pull --no-embed
   ```
4. **Don't block the conversation.** Entity detection and enrichment should happen
   alongside the response, not before it. The user shouldn't wait for brain writes
   to get an answer.

### What counts as notable

- People the user interacts with or discusses (not random mentions)
- Companies relevant to the user's work or interests
- Concepts or frameworks the user references or creates
- The user's own original thinking (ideas, theses, observations) -- highest value
- See `skills/_brain-filing-rules.md` for the full notability gate

### What to capture from the user's own thinking

Original thinking is the most valuable signal. Capture exact phrasing -- the user's
language IS the insight. Don't paraphrase.

- Novel observations or theses
- Frameworks, mental models, heuristics
- Connections between ideas that others miss
- Contrarian positions with reasoning
- Strong reactions to external stimuli (what triggered it and why)

## Media Workflows

Content the user encounters should be captured in the brain. File by PRIMARY
SUBJECT, not by format (see `skills/_brain-filing-rules.md`).

### Articles & Web Content

**Input:** URL shared by user, or article mentioned in conversation.

**Process:**
1. Fetch content (`web_fetch` or equivalent)
2. Extract: title, author, publication, date, full text
3. Classify content type — **用 LLM 判断，基于内容主体（讲什么），不要靠关键词机械匹配**：
   - **A股/财经/股票类** → 走 `news_data` 入库（参见 `news-data-ingest` skill）或 `finance/` wiki 编译
   - **非财经类（技术工具/AI/AI Agent等）** → 走 **macraw→macwiki** 路线（见下方）
   - **其他通用内容** → 原流程（entity extraction → people/companies/concepts）
   - **分类要点**：一篇「AI 算力产业链」文章，若侧重技术/架构/算力供给分析 → AI 类；若侧重个股估值/买卖/盘面 → 财经类。关键词匹配仅作兜底，主体讲什么就归什么。
4. **Save raw source** for provenance (see Raw Source Preservation below)
5. Analyze for the user: don't just summarize. What's interesting given what you
   know about them? Flag connections, contradictions, content opportunities.

**Write to:** appropriate directory per filing rules (about a person -> `people/`,
about a company -> `companies/`, reusable framework -> `concepts/`, raw data -> `sources/`)

#### macraw→macwiki 路线（手工/单次入库通用）

适用场景：微信公众号/博客/新闻等技术文章（如框架介绍、工具评测、技术趋势），尤其是与 AI/AI Agent 相关的开发者向内容。

**Step 1 — 存 macraw 原始稿**
- 将完整文章 markdown 内容写入 `macraw/<slug>.md`
- 类型设为 `media`（raw 原始材料）
- frontmatter 含 `source_url`、`domain: ai`、`status: raw`、`category: raw`
- 打标签以便后续检索

**Step 2 — 编译到 macwiki 对应目录**
判断内容属性（domain），选择 brain 目录。**目标目录必须是该 domain 的合法分类**（见 `~/.hermes/config/wiki_classification.yaml` 的 `domain_categories`），否则 compile 的 allow-list 会拒绝写入：
| 内容类型 | domain | macwiki 目标目录 | 示例 slug |
|---------|--------|-----------------|-----------|
| AI 技术/工具/模型 | ai | `ai/AI技术与模型/` | `ai/AI技术与模型/browser-harness-浏览器自动化框架` |
| AI Agent 实践/运维 | ai | `ai/AI技术与模型/` | `ai/AI技术与模型/openprose-declarative-ai-orchestration` |
| 阅读/文章类通用 | reading | `reading/科技前沿/` | `reading/科技前沿/knowledge-navigator-rag-alternative` |

#### 财经类内容路由（重要——主公多次纠正）

微信公众号/研报/调研纪要/群聊总结等财经类内容，不走 `news_data` 批量入库，走 macraw→macwiki 路线。路由规则如下：

**A. 宏观经济/专题研报（如中金、策略报告）**
- 目标：`finance/每日信息汇总/{YYYY-MM-DD}` — 追加为当日信息汇总的一个章节
- 示例：中金《韩股杠杆风险有多大》→ `finance/每日信息汇总/2026-06-29` 的「六、宏观专题」
- macraw slug：英文命名避免中文路径错误（如 `macraw/中金-韩股杠杆风险-2026-06-28`）

**B. 段子群/群聊每日总结**（docx 附件）
- 目标：`finance/每日信息汇总/{YYYY-MM-DD}` — 新建当日汇总页（无则建）或追加已有页
- 格式：五大板块分类（AI算力/半导体/光通信/储能/消费军工等），带推荐标的
- macraw slug：如 `macraw/段子群每日总结_2026-06-29`

**C. 个股调研纪要/电话会纪要**（docx 附件）
- 目标：`finance/个股分析/{代码}.{市场}-{中文名}` — **先搜索确认是否已有该个股 wiki，有则更新，无则新建**（2026-06-29 主公纠正：不要默认新建）
- Slug 命名规范：`{代码}.{市场}-{中文名}`（例 `002600.sz-领益智造`）
- 格式参考现有个股 wiki 模板（一、靠什么赚钱 → 二、赚得怎么样 → 三、增长点 → 四、风险 → 五、值得关注吗 → 附录验证点）
- macraw slug：英文命名（中文路径可能失败），如 `macraw/lingyi-zhizao-call-20260628`

**D. 非财经技术/AI 文章**
- 按上方 macraw→macwiki 表格路由
- 例 Browser Harness → `ai/AI技术与模型/`

> reading 域合法分类仅：`个人成长`、`人文历史`、`商业管理`、`投资理财`、`科技前沿`、`跨分类随机`、`archive`。技术/科技文章默认归 `科技前沿`，无 `articles` 分类。
- 编译为 `type: compiled`，domain 对应
- 内容包括：摘要、关键特性表、为什么值得关注、对比分析（如有）、适用场景
- body 开头 `[Source: 来源, URL, 日期]` 标注出处
- frontmatter 含 `provenance.raw_file` 指向 macraw slug，`provenance.workflow: "大象-compile"`
- tags 标注文章核心概念

**Pitfall：** 不要默认走 `news_data` 入库（那是 A 股财经专线）。非财经技术文章走 macraw→macwiki。分类按内容主体用 LLM 判断（关键词仅兜底）；确实模糊（如既讲技术又讲个股估值、无法分主次）时问主公。参见 `local-imports/news-data-ingest` skill 的 `references/stock-research-to-brain-wiki.md` 了解 stock research 类比路线。

### Videos & Podcasts

**Input:** URL (YouTube, podcast, etc.) or local audio/video file.

**Process:**
1. Get transcript -- speaker-diarized if possible (services like Diarize.io provide
   speaker-labeled, word-level timing)
2. **Save raw transcript** (both JSON and human-readable TXT)
3. Analyze: executive summary, key ideas, key quotes with speaker attribution,
   notable stories/anecdotes, people and companies mentioned
4. Extract and cross-reference all entities mentioned
5. **HARD RULE:** every video/podcast brain page MUST link to the raw diarized
   transcript. A page without transcript links is incomplete.

**Write to:** `media/videos/` or `media/podcasts/` with back-links to all entities.

**Quality bar:**
- Compelling headline (not "This video discusses...")
- Executive summary that makes you want to watch/listen
- Key Ideas as actual insights, not topic labels
- Verbatim quotes with real speaker names (not "speaker_0")
- All entities extracted with context and back-linked

### PDFs & Documents

**Input:** File path or URL.

**Process:**
1. Extract text (OCR if scanned/image PDF)
2. **Save raw source** for provenance
3. Summarize: executive summary + key sections + notable data
4. Extract entities
5. Cross-reference from entity pages

**Write to:** per filing rules (file by primary subject, not format).

### Screenshots & Images

**Input:** Image file.

**Process:**
1. Analyze content (OCR for text-heavy images, description for photos)
2. If tweet screenshot: extract text, author, date, route to social media workflow
3. If article screenshot: extract text, route to article workflow
4. If data/chart: extract data points, describe findings

**Write to:** depends on content -- route to the appropriate workflow above.

### Meeting Transcripts

**Input:** Transcript from meeting recording service, or manual notes.

**Process:**
1. Pull full transcript (source of truth -- AI summaries are medium-low trust)
2. **Save raw transcript** for provenance
3. Write meeting page with YOUR analysis above the line, raw transcript below
4. **Entity propagation (MANDATORY):** for each attendee and company discussed:
   - Update their brain page State section if new info surfaced
   - Append to their Timeline with link to the meeting page
   - Create page if person/company is notable and has no page yet
5. A meeting is NOT fully ingested until all entity pages are updated

**Write to:** `meetings/YYYY-MM-DD-short-description.md`

**What makes a good meeting page:**
- Reveals the real crux, not a bullet dump
- Connects to existing brain pages (people, companies, deals)
- Flags what changed (status, decisions, new info)
- Names tension or what was left unsaid
- Captures actual dynamic, not performative summary

### Social Media Content

**Input:** Tweet, thread, or social media post.

**Process:**
1. Fetch full content (thread, quote tweets, context)
2. If images present: OCR via vision model for full text extraction
3. Summarize: what's being said, why it matters, who's involved
4. Extract entities and update brain pages
5. Include direct link to the original post (MANDATORY for citations)

**Write to:** `media/x/` for daily aggregation, or entity-specific directories
if the post is primarily about a person/company.

## Raw Source Preservation

Every ingested item must have its raw source preserved for provenance.

**Use `gbrain files upload-raw` for automatic size routing:**
```bash
gbrain files upload-raw <file> --page <page-slug> --type <type>
```

- **< 100 MB text/PDF**: stays in git (brain repo `.raw/` sidecar directories)
- **>= 100 MB OR media** (video, audio, images): uploaded to cloud storage
  via TUS resumable upload, `.redirect.yaml` pointer left in the brain repo

The `.redirect.yaml` pointer format:
```yaml
target: supabase://brain-files/page-slug/filename.mp4
bucket: brain-files
storage_path: page-slug/filename.mp4
size: 524288000
size_human: 500 MB
hash: sha256:abc123...
mime: video/mp4
uploaded: 2026-04-11T...
type: transcript
```

**Accessing stored files:**
- `gbrain files signed-url <storage-path>` -- generate 1-hour signed URL for viewing/sharing
- `gbrain files restore <dir>` -- download back to local from cloud storage

Use `put_raw_data` in gbrain to store raw API responses and metadata (JSON, not binary).

## Test Before Bulk

When processing multiple items (batch video ingestion, bulk meeting processing, etc.):

1. **Test on 3-5 items first.** Run in test mode if available.
2. **Read the actual output.** Is the quality good? Are titles compelling (not
   "This video discusses...")? Are entities extracted and back-linked? Is the
   format clean?
3. **Fix what's wrong** in the approach/skill, not via one-off patches.
4. **Only then: bulk execute** with throttling, commits every 5-10 items.

The marginal cost of testing 3 items first is near zero. The cost of cleaning
up 100 bad pages is enormous.

## Quality Rules

- Executive summary in compiled_truth must be updated, not just timeline appended
- State section is REWRITTEN, not appended to. Current best understanding only.
- Timeline entries are reverse-chronological (newest first)
- Every person/company mentioned gets a page if notable (see filing rules)
- Link types: knows, works_at, invested_in, founded, met_at, discussed
- Source attribution: every timeline entry includes [Source: ...] citation
- Back-links: every entity mention creates a back-link (Iron Law)
- Filing: file by primary subject, not format or source (see filing rules)

## Anti-Patterns

- **Appending to State sections.** State is rewritten with the current best understanding on every update. Append-only State sections grow stale and contradictory.
- **Ingesting without back-links.** An unlinked mention is a broken brain. Every entity mentioned must have a back-link from their page to the page mentioning them.
- **Skipping raw source preservation.** Every ingested item must have its raw source preserved. A brain page without provenance is unverifiable.
- **Bulk processing without sample test.** Test on 3-5 items first. Fix quality issues in the approach, not via one-off patches.
- **Paraphrasing the user's original thinking.** The user's exact language IS the insight. Capture verbatim phrasing for ideas, theses, and frameworks.
- **Stock wiki: 默认新建而不是更新已有页面。** 入库个股调研纪要/分析前，必须先用 `search` 或 `query` 确认该个股（按代码+名称）是否已有 wiki 页。有则更新其 compiled_truth（追加新信息到对应章节），无则新建。新建 slug 必须符合 `{代码}.{市场}-{中文名}` 格式（如 `002600.sz-领益智造`），不得用英文名/拼音（如 `002600.sz-lingyi-zhizao`）。——主公 2026-06-29 纠正
- **macraw slug 含中文路径失败：** `macraw/` 层级的 slug 含中文有时会触发 `addTag failed` 导致页面创建失败。macraw slug 优先用英文/拼音 + 日期（如 `lingyi-zhizao-call-20260628`），避免纯中文字段。macwiki 层级（`ai/AI技术与模型/` `finance/个股分析/` ）中文可正常工作。——2026-06-29 Session Pitfall
- **财经研报/群聊总结 不要走 `news_data` 入库。** 这类内容知识沉淀价值 > 事实归档价值，走 macraw→macwiki 路线编译到 `finance/每日信息汇总/`。——参见 `news-data-ingest` skill 的「不适用」小节

## Output Format

```
INGESTED: [title]
==================

Page: [slug]
Type: [person / company / meeting / media / concept]
Source: [source description]

Entities detected: N
- [entity] -> [created / updated] ([slug])

Back-links created: N
Timeline entries: N
Raw source: [preserved at path / uploaded to cloud]
```

## Tools Used

- Read a page from gbrain (get_page)
- Store/update a page in gbrain (put_page)
- Add a timeline entry in gbrain (add_timeline_entry)
- Link entities in gbrain (add_link)
- List tags for a page (get_tags)
- Tag a page in gbrain (add_tag)
- Store raw data in gbrain (put_raw_data)
- Check backlinks in gbrain (get_backlinks)
