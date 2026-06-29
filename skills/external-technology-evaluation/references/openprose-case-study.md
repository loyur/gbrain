# OpenProse Case Study

> 评估日期：2026-06-29 | 执行：朱雀(zhuque) + 白虎(baihu) + 青龙(qinglong)
> 父 skill：`external-technology-evaluation`

## 研究结论

OpenProse（YC Spring 2026, $1.25M, 声明式 AI 编排语言）**暂不引入**：
1. 与 Hermes 现有体系高度重叠（delegate_task、skills、cron、prompt caching）
2. Reactor 运行时依赖外部模型 API，与主公本地方案偏好冲突
3. 不成熟（3 人团队，1.5k stars）

## 借鉴落地 A：Skill Frontmatter 接口标准化

**理念来源**：OpenProse 的 contract 设计——每个合约显式声明 `Requires`/`Maintains`。

**落地成果**：
- `requires`/`ensures` 字段，格式 `"类型:值"` 数组
- lint 脚本：`~/.hermes/scripts/skill_frontmatter_lint.py`（status/--skill/--check-refs/--json）
- 5 个试点 skill：hermes-agent、hermes-review-gate、ingest、news-data-ingest、stock-analysis
- README：`~/.hermes/docs/plans/skill-frontmatter-standardization-README.md`

**扩展方向**：skill_view 展示契约 → CI 门禁 → 自动编排匹配

## 借鉴落地 B：Cron 指纹跳过

**理念来源**：OpenProse Reactor 的"花费跟着变化走"——输入不变就跳过。

**落地成果**：
- 核心脚本：`~/.hermes/scripts/cron/lib/fingerprint.py`（check/update/status/clear）
- 指纹存储：`~/.hermes/cron/fingerprints.json`（自动创建，gitignored）
- 已覆盖 10 个 P0 job（5 crawl + 5 postcrawl-refine）
- commit：`636b4341f118120fb5352080cfbca5507f0648dd`
- README：`~/.hermes/docs/plans/cron-fingerprint-skip-README.md`
- 周度分析 cron：`openprose-fingerprint-weekly-review`（每周五 09:00 微信推送）

**扩展方向**：扩大 31+ 全量 → 粒度升级(script+input) → 跳过率监控

## 后续 Plan

`~/.hermes/plans/openprose-followup-plan.md`

P0(扩大覆盖) > P1(粒度升级) > P2(监控看板) > P4(CI门禁) > P3(skill_view) > P5(watch生态)
