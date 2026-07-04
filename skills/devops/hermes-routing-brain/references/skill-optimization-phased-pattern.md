# 技能优化 3 阶段模式

> 当主公说「让 XX 重新研究/优化 XX skill」时，采用本模式。

## 触发条件

- 主公要求「研究优化 `<skill>`」或「重新研究 `<skill>` 并优化」
- 技能文件严重臃肿（>500 行，Pitfall/Anti-pattern 长期内联未收敛）
- 版本号长期未更新（`version: 0.x.x` 数月不变）

## 流程概述

```
朱雀研究 → Phase 1 安全重构 → Phase 2 流程加固 → Phase 3 自动闭环
                  ↓                    ↓                    ↓
             review_gate          review_gate          review_gate
```

每 Phase 串行执行（朱雀方案→青龙执行→review gate→commit→下一 Phase），不等主公逐项确认。

---

## Phase 0：朱雀研究

派朱雀做 L4 研究，产出结构化报告，包含：

- A. 结构健康度（臃肿度评估、重复内容密度、外迁建议）
- B. 流程完整性（闭环断点分析）
- C. Pitfall 收敛分析（分类 → 可移除 → 保留清单）
- D. 优化机会（优先级 P0~P3）
- E. 风险与遗漏
- F. 实施建议（落地顺序、执行角色、验证设计）

**边界**：朱雀只出报告不改文件。报告写至 `/tmp/<skill>_optimization_report.md`。

---

## Phase 1：安全重构

**原则**：纯文件结构变更，不改任何运行逻辑。无功能影响的变更不走高 tier review。

**标准步骤**：

1. **Pitfalls 外迁**：将 `SKILL.md` 中内联的 Pitfall / 反模式 / 实战复盘拆到独立 `pitfalls/` 目录：
   - `pitfalls/index.md` — 分类索引（基础设施/流程/执行/治理）
   - `pitfalls/<kebab-name>.md` — 单条或同主题的 Pitfall 合集
2. **Reference 清理**：合并内容过时的 reference，删除一次性操作记录：
   - `references/<date>-` 命名的会议纪要和一次性复盘 → 精华合并到现存 reference 后删除
3. **SKILL.md 重构为合约层**：
   - Contract（版本、触发、红线、排除集）
   - Run Modes 快速入口选择表
   - 必读纪律（不可外迁的铁律）
   - 快速检查索引（需要什么 → 哪个 reference）
   - Path Classification（走 git / 不走 git）
   - AI Wiki Record Template
   - Anti-Patterns 摘要（SSOT 保留，长内容走 reference）
   - References 列表
   - 目标：原行数 1/5 ~ 1/4（如 1800 → 300-400 行）
4. **Version bump**：skill frontmatter version + changelog
5. **全局 consistency**：交叉引用（wikilinks）全部正确
6. **验证**：若有验证脚本则跑，确认文件结构可达

**执行角色**：青龙（L2，文件重构）  
**Review tier**：`--tier low`（纯 docs）

---

## Phase 2：流程加固

**原则**：修复 Phase 0 研究中发现的代码/配置层面的根本问题。Phase 1 不碰的逻辑缺陷在此 Phase 修。

**常见加固项**：
- Provider/API 预检测（如 prewarm API ping）
- 候选池/任务队列空检测 + 短路跳过
- 默认模型/fallback 模型加固（避免已知 bug 复发）
- 遗漏的脚本逻辑补全

**执行角色**：青龙（L2，代码+配置变更）  
**Review tier**：`--tier medium`（涉及脚本和配置变更）

---

## Phase 3：自动闭环

**原则**：补全 Skill 的自动化闭环环节，减少人工操作。

**常见闭环项**：
- 标准注册接口（如 `scripts/register_candidates.py`）
- 收口时自动触发 Rainevo crystallize
- 定期自我审计 cron（文件完整性、一致性检查）
- 定期摘要/汇总 cron

**执行角色**：青龙（L2-L3，代码 + cron 注册）  
**Review tier**：`--tier low`（新脚本 + docs 变更）

---

## 验收标准

- [ ] 每个 Phase 独立 review gate + commit
- [ ] `git show --stat` 每个 commit 只动 allowed paths
- [ ] Phase 1：SKILL.md ≤ 原行数 1/4，pitfalls/ 目录完整
- [ ] Phase 2：root cause 问题已修复或缓解
- [ ] Phase 3：自动化闭环脚本和 cron 已注册
- [ ] 全链路完成后跑一次 `--uncommitted` review gate
