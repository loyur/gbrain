# qingshe-self-check 轻量门禁落地（2026-06-16）

> 朱雀→主公→青蛇 全链路案例。演示 4 阶段完整落地：朱雀研究评估 → 主公拍板 → 青蛇实施 → 大象 2 件套 verification + crystallize。

## 触发

主公问："研究这两个（ICR + PerfCodeBench）能否提升青蛇的执行力？"

## 流程

### 纠正（Pitfall 55）
大象最初自己 `web_extract` 分析 → 主公纠正 **"研究任务应该朱雀把"** → 改派朱雀。

### 朱雀研究
- 读 2 项目：ICR（BFS/DFS over LLM，TypeScript，668 stars）和 PerfCodeBench（性能 benchmark，不直接相关）
- 判定：ICR=中（思想对但资源爆炸），PerfCodeBench=低（直接用不对但四件套结构可借鉴）
- **朱雀建议：选 C（PerfCodeBench 四件套） + 嵌入 B 的极简 self-critique（+1 LLM call）**
- 3 个关键风险：ICR 资源爆炸、语言生态错位、benchmark 范围错位

### 主公拍板
"按 A 落地"（按朱雀建议的青蛇实施）

### 青蛇 4 Phase 实施（`qingshe` profile → delegate_task）
| Phase | 产出 | Commit |
|---|---|---|
| 1 | SKILL.md + 4 件套模板（baseline/intent/candidate/harness） | `d108f04` |
| 2 | qingshe_self_critique.py（+1 LLM call, fail-open） | `50301c5` |
| 3 | gates.md 追加青蛇自检门禁规则 | `ff346b1` |
| 4 | dry-run 验证（2 回测：PASS/PASS_WITH_NOTE） | `/tmp/qingshe_self_check_dryrun_20260616.md` |

### 大象收口
- 2 件套 path 抽查：3 commit 全部在允许路径内 ✅
- Crystallize: `pass` / domain=`process` — 5 条原子结论
- Fusion pipeline: auto_confirm + retry_pending 跑通

## 发现

1. **.gitignore `/profiles/**`**：新增 profiles/ 下文件被 git 忽略，需 `git add -f`（建议修 .gitignore 加 `!profiles/**/skills/**`）
2. **青蛇 provider 链不可用**：xunfei + unicom-cloud 均 401/403，全靠 deepseek-v4-flash 兜底；脚本 fail-open PASS_WITH_NOTE 验证通过
3. **delegate_task 工具数不足**：青蛇子任务用了 50 次工具后 max_iterations 截断 Phase 3/4 → 大象补收口

## 经验

- 研究/评估类任务 → 朱雀（Pitfall 55 纠正）
- 朱雀出推荐 → 主公拍板 → 青蛇实施 的全链路在本次 session 首次完整运行且成功
- 4 件套 + self-critique 模式可推广到 qinglong/baihu profile
