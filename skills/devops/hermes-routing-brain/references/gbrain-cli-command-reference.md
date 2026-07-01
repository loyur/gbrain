# Gbrain CLI 命令参考（subprocess 可用 vs MCP-only）

> **发现问题背景**：`sag_retrieval/` 模块 `gbrain_bridge.py` 用 `subprocess.run(['gbrain', 'facts', 'list', '--entity', slug])` 调用了不存在的 CLI 命令。gbrain CLI 和 MCP server 暴露不同的工具集——MCP 工具有更多高级功能，CLI 只提供基础命令。
>
> 写 subprocess 包装器前，先 `bun run src/cli.ts --help` 确认命令是否存在。

## 调用方式

`gbrain_exec.sh` → `cd gbrain/ && bun run src/cli.ts <command>`

Python 侧通过 `engine_bin()`（`scripts/engine.py`）解析为 `gbrain_exec.sh` 的绝对路径。

## ✅ CLI 可用命令（subprocess 安全）

### 页面操作
| 命令 | 用途 | 备注 |
|------|------|------|
| `gbrain get <slug> --json` | 读取完整页面 | ✅ 最可靠，返回原始 markdown |
| `gbrain put <slug>` | 写入页面 | 写操作 |
| `gbrain list [--type T] [--tag T] [-n N]` | 列页面 | 可替代 facts list |

### 搜索
| 命令 | 用途 | 备注 |
|------|------|------|
| `gbrain query <question> --json --limit N` | 混合搜索（向量+关键词） | ✅ 主力搜索 |
| `gbrain search <keyword> --json --limit N` | 关键词搜索（tsvector） | ✅ 精准匹配 |
| `gbrain ask <question> --json` | query 别名 | 同上 |

### 关联/图谱
| 命令 | 用途 | 备注 |
|------|------|------|
| `gbrain backlinks <slug>` | 入链 | — |
| `gbrain graph <slug> [--depth N]` | 图谱遍历 | 返回节点 |
| `gbrain tags <slug>` | 标签列表 | 替代部分 facts 功能 |
| `gbrain timeline [<slug>]` | 时间线 | 替代部分 facts 功能 |

### 其他
| 命令 | 用途 | 备注 |
|------|------|------|
| `gbrain salience [--days N]` | 情绪+活动排序 | 替代 recall |
| `gbrain stats` / `gbrain health` | 诊断 | — |
| `gbrain code-def/code-callers/code-callees` | 代码分析 | v0.20+ |

## ❌ MCP 专用（CLI 不支持）

以下通过 `mcp_rainevo_*` 工具暴露，不能 `subprocess(['gbrain', ...])` 调用：

| 需要 | MCP 工具 | CLI 等效替代 |
|------|---------|-------------|
| 实体事实 | `mcp_rainevo_recall` | `gbrain get <slug>` + markdown 解析 |
| 结构化事实 | `mcp_rainevo_takes_list` | `gbrain get` + 正文 facts fence 解析 |
| facts list | *不存在* | 用 `gbrain get` + markdown 提取 |
| recall | *不存在* | `gbrain query <entity>` + `gbrain salience` |
| 多跳思考 | `mcp_rainevo_think` | `build_sag_arm()` 模块 |

## 编写 subprocess 包装器的检查清单

1. `cd ~/.hermes/skills/rainevo/gbrain && bun run src/cli.ts --help` 看完整命令列表
2. 对每个要包装的命令：用 `--help` 确认参数签名
3. 如果命令不在 CLI 列表中，查 MCP 工具或找替代方案
4. `engine_bin()` 返回 `gbrain_exec.sh` 路径，不是 `gbrain` 二进制
5. timeout 设 30-60s，cwd 设 `~/.hermes/`

## 典型 fallback 链

```
gbrain facts list --entity <slug>   ✗ 不存在
  └─ gbrain get <slug> --json       ✓ 读取全页 + markdown 解析 facts fence
  └─ gbrain query <entity> --json   ✓ 混合搜索关联内容
  └─ gbrain backlinks <slug>        ✓ 找到引用该实体的页面
```
