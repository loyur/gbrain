# Pre-Dispatch Diagnostic Sweep（加固查模式）

> 当主公说「加固查一下」「扫一遍」「全链路查」或等效语时触发。
> 触发后**: 不直接写 brief 派工 → 先全栈扫 → 分类结果 → 主公选 scope → 再派工。

## 触发条件

- 主公明确说「加固查一下」或「加固查」
- 主公说「扫一遍」「全链路查清楚」「看看还有没有别的」
- 发现主症状是某子系统/配置/端口/端点变更的遗留（如 18085→11443 pivot 漏了 dispatcher prewarm）

## 扫描协议（5 步，~5-10min）

### Step 1: 症状锁定
确认失败/异常的具体表现：
- cron stderr（`last_status: error` + phase/outcome）
- health check error
- 用户描述
- process log / launchd log

### Step 2: 并发探针
同时对 3-5 个相关子系统做只读探测（不阻塞，并发）：

| 子系统 | 探测命令 | 确认项 |
|---|---|---|
| 脚本引用 | `grep -rn '18085\|18088\|llama-server' scripts/ skills/ config/` | 剩余硬编码 |
| 进程 | `lsof -nP -iTCP:18085 -sTCP:LISTEN; lsof -nP -iTCP:11434 -sTCP:LISTEN` | 端口状态 |
| plist | `launchctl print gui/$UID` | 服务 loaded/unloaded |
| 模型 | `ollama list; ollama show qwen27b` | 模型可用性 |
| git log | `git log --oneline -5 -- <affected_files>` | 最近落地 |
| config | `grep -n 'endpoint\|provider' ~/.hermes/config.yaml` | 配置对齐 |

### Step 3: 发现分级
按 3 类标记每处发现，不出**未分级**的列表：

- **🔴 运行时阻塞**（cron 链路断、dispatcher 失败、进程起不来、端口无 listen）→ **必须 fix**
- **🟡 文档/测试/引用过时**（注释、SKILL.md、rules、test 有老引用但功能未坏）→ **应同步改**
- **⚪ 无关但注意到**（其他任务残留 M、不相关模块改动）→ **不动，标注"备注"**

### Step 4: scope 建议
给出选项（主公选一个）：

| 选项 | 范围 | 风险 | 用时估计 |
|---|---|---|---|
| A（最小） | 仅 🔴 运行时阻塞 | 不修 🟡 下次还会踩 | 10-20min |
| B（推荐） | 🔴 + 🟡 全部 | 一次性收口，减少返工 | 30-60min |
| C（全清） | 🔴 + 🟡 + ⚪（其他 M） | 一起清完，但有越界风险 | 60-90min |

### Step 5: 等主公选 scope
- 给选项后**不**直接派工
- 主公选完后再写 brief 派工
- 派工 brief 按选中的 scope 限定 allowed_files

## 输出格式

```markdown
**发现汇总**（分级标记）

🔴 runtime 阻塞（N 处）：
- 文件 A: 描述
- 端口 B: 未 listen

🟡 文档/测试过时（M 处）：
- 文件 C: 注释含旧引用
- 文件 D: test 用旧 endpoint

⚪ 其他（K 处）：
- 文件 E: 不相关 module 变化（其他任务残留）

**建议**：选 B（🔴+🟡 全部一次性收口，~30min）
```

## 关键原则

1. 发现分级后直接列给主公，**不给范围外的直接派工**（主公先选 scope）
2. 分级必须明确风险标记 🔴/🟡/⚪，**不让主公猜**每个发现的严重性
3. 同一类发现**归类并组**，不逐条列 20 个单行（过长破坏 readability）
4. 🔴 修复优先派工；🟡 可归入同一批或单独批次；⚪ 留主公主动维护（wiki 类目清理等）
5. 发现包含但不限于：runpath 配置、references 文档、SKILL 描述、rules 规则、测试用例、profile config 对齐、port/endpoint 残留

## 实战案例

- **2026-06-24 Ollama 迁移加固查**：主公说「加固查一下」对待 dispatcher BLOCKED 的根因 → 大象并发 grep scripts/ skills/ config/ tests/ 共 23 处 18085 引用 + launchd plist 状态 + 端口确认 + `~/.gbrain/config.json` 对齐 → 分级 4🔴 + 7🟡 + 3⚪ → 主公选 C（全清）→ 分 5 批 12 commit 收口。
