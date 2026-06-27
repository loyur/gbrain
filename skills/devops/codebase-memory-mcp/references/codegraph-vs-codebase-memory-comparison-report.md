# CodeBase Memory MCP vs CodeGraph — 对比研究报告摘要

> 研究日期：2026-06-27 | 研究者：朱雀

## 结论

**CodeBase Memory MCP 全面替换 CodeGraph。** CodeGraph 已确认退役。

## 核心对比

| 维度 | CodeGraph | CodeBase Memory |
|------|:---:|:---:|
| **MCP 工具数** | 4 | 14 |
| **索引速度** | ~1.5s/5 文件（auto-sync） | ~7s/6,673 文件 |
| **查询响应** | 未压测 | 亚 ms（含进程启动 ~230ms） |
| **节点数** | 44,950 | 95,465 |
| **变化检测** | ❌ | ✅ detect_changes |
| **复杂度分析** | ❌ | ✅ Cypher 查询 |
| **架构概览** | ❌ | ✅ get_architecture |
| **ADR 管理** | ❌ | ✅ manage_adr |
| **运行时** | Node.js ~445MB 4 进程 | 纯 C 静态二进制 |

## CodeGraph 被禁根因

1. **auto-sync 性能灾难** — 每次文件改动触发 ~1.5s 重索引，daemon.log 记录 216 次
2. **config.yaml 缺少 `--path` 参数** — 导致 MCP 暴露 0 个工具
3. **watchdog 进程膨胀** — 4 个衍生进程 + 60s 超时杀主进程
4. **SmallCode CODE_GRAPH_DB 联动从未真正生效** — 指向目录为空

## 与 CRG 的关系

CodeBase Memory 与 CRG 互补而非替代：
- CRG：审查专用（review_gate.sh 门禁、变更驱动分析、社区/流检测）
- CodeBase Memory：探索/研究用（架构概览、Cypher 查询、语义搜索、ADR 管理）
- 变化检测可交叉验证

## 白虎适配

CodeBase Memory 完美覆盖白虎审查场景：
- `detect_changes` 交叉验证 CRG 结果
- `trace_path` 调用链追踪
- `get_architecture` 架构违反检查
- 纯 C 低资源消耗（白虎用 qwen27b 本地模型）
