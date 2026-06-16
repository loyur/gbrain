# Memory 管理教训（2026-06-16 实战）

> 大象 memory 是跨任务稳定铁律 cache，不是真相源。rules/*.md / SKILL.md 才是。

## 实战 1：memory tool `replace` 替换整条 entry 而非子串

**坑**：用 `memory(action='replace', old_text='L2/L3直派不列选项', content='新内容')` 时，工具找到包含 `old_text` 的整条 entry 并**完整替换**——不是只替换匹配的子串。随后该 entry 中所有其他信息（派工规则、玄武状态、inc ID 等）**全部丢失**，需要手动补回。

**症状**：一条 entry 原本含 5 条独立规则，replace 后只剩新写入的 1 条。

**修法**——使用 memory tool `replace` 前必做：
1. 先 `read_file ~/.hermes/memories/MEMORY.md` 看内存中该 entry 的**完整内容**
2. 确认是否真的需要替换整条（不只是其中一部分）
3. 如果只需改其中一部分字段：
   - **(a) 用更短的 old_text 定位**：确保 old_text 是该 entry 的**唯一标识性前缀**（如开头 ~40 字符）
   - **(b) 在 content 参数中重建完整 entry**：包含旧条目的所有有用信息 + 新改动，**不**只写改动的部分
4. 如果整条需要拆分（一条含 N 个独立主题）→ 删除旧 entry，添加 N 条新 entry，不走 replace
5. replace 后立刻 `read_file MEMORY.md` 验证完整性

**反例信号**：
- old_text 短于 entry 内容的 30%（大概率是子串而非全条标识符）
- content 参数只写改动部分，没有重建旧信息
- 旧 entry 含多种主题的并列信息（如"派工规则+玄武状态+inc ID"同一条）

## 实战 2：仅 confirmed 的系统事实写 memory，不写 session 假设

**坑**：memory 里写"CLI headless有config待修"——zcode 实际没有外部 CLI 二进制，该结论是 session 假设，不是 verified 事实。写入 memory 后误导了后续会话。

**正确边界**：
- ✅ memory 适合：已验证的路径/凭证/模型/仓库/权限/铁律
- ❌ memory 不适合：CLI 存在性假设（先 `which <cmd>` 验证）、对工具功能的猜测、session 中尚未验证的技术结论

**自查清单**——写入前问自己：
1. 这是通过 `which`/`ls` 验证过的，还是 LLM 推理出的？→ 需验证
2. 这是跨会话铁律，还是本次 session 的观察？→ session 观察不写
3. 这是"我相信 X 应该存在"，还是"我确认 X 确实存在"？→ 需确认

## 实战 3：memory 需大改/精简时 → 派朱雀

**模式**：主公"让朱雀重新审核和精简一下memory" → 派朱雀读 MEMORY.md，出精简方案，大象落地。

**Why 朱雀**：
- 朱雀只读不改，不会误改 memory
- 朱雀能全局 review（去重/合并/压缩/删除过期），给出结构化建议
- 朱雀出方案后大象落地（`memory` 工具操作），不跑 review_gate（memory 不受 git 管理）

**流程**：
1. 确认 memory 需要精简/审核
2. 派朱雀（delegate_task）：读 `~/.hermes/memories/MEMORY.md`，按原则出精简方案
3. 方案给主公拍板
4. 大象逐条 add/remove/replace 落地

**例外**：2-3 条以内的小调整（修正措辞、更新日期），大象自修即可。

## 核心原则

- Memory 是 **cache，不是真相源**——细节在 rules/*.md 和 SKILL.md
- 每条 120-180 chars 极限 250 chars；总占用 < 50%
- 删除已修复的 bug 细节、合并重叠条目、压缩长叙事保留结论
- 稳定铁律：模型以 config.yaml 为准、真相源顺序、角色路由、仓库边界、安全铁律
