# macwiki 定期巡检路由模式实战案例

> 2026-07-04 落地。主公要求 macwiki 每日 09:00 + 21:00 自动巡检。

## 路由链路

朱雀（研究方案）→ 玄武（执行巡检 + 出报告）

## 步骤

1. **朱雀研究方案** — dispatch 朱雀 via `delegate_task` 产出巡查项清单、告警阈值、报告模板
2. **写玄武 patrol brief** — 写入 `/tmp/macwiki_patrol_brief_for_xuanwu.md`，包含 P0-P5 检查项
3. **创建 cron** — 两条 no_agent cron job 通过 wrapper 脚本 dispatch 玄武
4. **cron wrapper 脚本** — 调用 `hermes --profile xuanwu chat -q "$(cat /tmp/macwiki_patrol_brief_for_xuanwu.md)" --yolo`

## 关键纠正

初始方案设计了 no_agent shell 脚本做纯文件检查（零 token 成本）。主公纠正：
> "要用玄武，玄武本身工作就是处理 wiki，不要怕消耗玄武 token"

修正为 wrapper 脚本 dispatch 玄武 agent 执行，使用 LLM 分析判断。

## Cron 配置

| job_id | name | schedule | script |
|--------|------|----------|--------|
| `047352397eac` | macwiki-patrol-morning | `0 9 * * *` | `cron/macwiki_patrol_dispatch.sh` |
| `f17947b0a2e5` | macwiki-patrol-evening | `0 21 * * *` | `cron/macwiki_patrol_dispatch.sh` |

### 脚本路径
- `~/.hermes/scripts/cron/macwiki_patrol_dispatch.sh`

### 玄武 patrol brief
- `/tmp/macwiki_patrol_brief_for_xuanwu.md`

## 巡查项（P0-P5）

| 优先级 | 检查项 | 方式 |
|--------|--------|------|
| P0 | 索引一致性 — index.md 声明 vs 实际文件数 | 递归统计 |
| P1 | 时间戳异常 — 各板块最久未更新天数 | macOS `stat -f "%m"` |
| P2 | raw 积压 — macraw 未编译内容 | 目录对比 |
| P3 | log 异常 — fail/error/blocked | `grep` |
| P4 | 空板块检查 | 声明 0 篇的板块 |
| P5 | 文件名规范化（写操作） | 调用 `scripts/wiki_filename_normalize.py --apply` 清理不可读命名，白名单排除时序目录 |

## 报告策略

- 一切正常 → 输出"一切正常 ✅"（轻量证明）
- 发现问题 → 输出完整结构报告标记 ⚠️/❌
