# 方案：Skill Frontmatter 接口标准化 + Cron 指纹跳过

> 背景：研究 OpenProse 后不引入，但两个理念值得借鉴
> 本文件给出可执行落地方案

---

## 方案 A：Skill Frontmatter 接口标准化（requires/ensures）

### 1. 结论先行

在 SKILL.md 的 YAML frontmatter 中增加 `requires` 和 `ensures` 字段，使每个 skill 的依赖和产出显式化。不引入 OpenProse，不改框架源码，纯 frontmatter 协议 + 一个校验脚本。

### 2. 字段设计

```yaml
---
name: my-skill
description: "xxx"
# === 新增字段 ===
requires:
  - "skill:some-other-skill"        # 依赖另一个 skill
  - "module:psycopg2"               # 依赖 Python 模块
  - "env:DATABASE_URL"              # 依赖环境变量
  - "tool:web_search"               # 依赖 Hermes 工具
  - "service:ollama:11434"          # 依赖外部服务
  - "file:~/.hermes/config.yaml"    # 依赖配置文件
  - "table:public.stock_daily"      # 依赖数据库表（文档用途）
ensures:
  - "output:report-json"            # 产出结构化报告
  - "state:wiki-compiled-page"      # 维护 Wiki compiled 页面
  - "side-effect:cron-state"        # 更新 cron 运行状态
  - "data:memory-l1-index"          # 维护索引
---
```

**类型定义（TypeScript 风格，仅用于文档和校验器）：**

```
requires: (string)[]  # 每条为 "类型:值" 格式
ensures:  (string)[]  # 同格式

# 允许的类型
type Constants = "skill" | "module" | "env" | "tool" | "service" | "file" | "table" | "command"
type Output   = "output" | "state" | "side-effect" | "data" | "report" | "wiki" | "database" | "memory"
```

**原因**：数组比对象简单，字符串比嵌套结构更易写易读。"类型:值" 前缀分类足以让 skill_view 做分组展示和交叉引用检查。

### 3. 改哪些文件

| 文件 | 变更内容 | 工作量 |
|------|---------|--------|
| `～/.hermes/docs/hermes-skill-frontmatter-spec.md` | **新建**：frontmatter 规范文档，含 requires/ensures 字段定义、示例、校验规则 | 0.5h |
| `～/.hermes/scripts/skill_frontmatter_lint.py` | **新建**：校验脚本，扫描 skills/ 下所有 SKILL.md，检查 requires/ensures 格式、cross-reference 合法性 | 1.5h |
| `～/.hermes/skills/` (首批 5 个核心 skill) | 逐个加 requires/ensures（模板先行，分批落地） | 1h |
| `～/.hermes/scripts/skill_index_collector.py` | **可选增强**：index 中包含 requires/ensures 字段，输出到 reports/skill-index/latest.json 的 skill 详情中 | 0.5h |
| `～/.hermes/scripts/skill_view_enhancer.py` | **可选增强**：在 skill_view 输出中展示 requires/ensures 的接口契约摘要 | 1h |

### 4. 兼容性策略

**原则：逐步追加，不破坏兼容性**

- YAML frontmatter 解析器已支持未知字段（静默忽略），因此现有 126 个 skill 目录（30 active + 96 disabled）**不受任何影响**
- 不加 requires/ensures 的 skill 在 lint 脚本中仅产生 `WARN: missing requires/ensures`，不会报错
- disabled 目录下的 skill 可以跳过，只标注 active 的和重要的

**分批落地计划：**

| 阶段 | 范围 | 说明 |
|------|------|------|
| **P0** | 5 个核心 skill 模板先行 | rainevo, qwen27b, hermes-agent, portfolio-accounting-rules, ocr-and-documents — 主公先过格式 |
| **P1** | active 的 30 个 skill | 逐个按依赖关系加 requires/ensures |
| **P2** | 常用的 disabled skill | 按需，不强制 |
| **自动发现** | lint 脚本 | 定期扫描缺失项，提示但不阻塞 |

### 5. 落地步骤

```
Step 1: 新建规范文档 docs/hermes-skill-frontmatter-spec.md
Step 2: 新建校验脚本 scripts/skill_frontmatter_lint.py
Step 3: 首批 5 个 skill 加 requires/ensures（主公审格式）
Step 4: 校验脚本跑一遍验证 → 修复 cross-reference 断裂
Step 5: 可选集成到 skill_index_collector.py 的索引输出
Step 6: 分批扩展其余 active skill
```

### 6. 验证方式

```bash
# 格式校验（全部 skill）
python3 ~/.hermes/scripts/skill_frontmatter_lint.py

# 单 skill 验证
python3 ~/.hermes/scripts/skill_frontmatter_lint.py --skill rainevo

# cross-reference 断裂检测
python3 ~/.hermes/scripts/skill_frontmatter_lint.py --check-refs

# 集成到 skill index（可选）
python3 ~/.hermes/scripts/skill_index_collector.py --include-contracts
```

### 7. 工作量汇总

| 项目 | 预估 |
|------|------|
| 规范文档 + 校验脚本 | 2h |
| 首批 5 个 skill 标注 | 1h |
| 余下 25 个 active skill (P1) | 2h |
| skill_view 增强集成 | 1h（可选） |
| **合计** | **4-6h（核心2h）** |

---

## 方案 B：Cron job 指纹跳过

### 1. 结论先行

在 no_agent cron wrapper 执行前做文件/输入指纹检查，无变化直接跳过——不需要 OpenProse，纯脚本实现。已有 `cron_guard.sh` 基础设施（`scripts/cron/lib/cron_guard.sh`），指纹跳过作为第3道 guard 加入。

### 2. 整体逻辑

```
┌─ cron tick ───────────────────────────────┐
│  1. cron_guard::early_stamp               │  ← 已有
│  2. cron_guard::mem_preflight             │  ← 已有
│  3. cron_guard::fingerprint_check (新)     │  ← 本次新增：输入不变则跳过
│  4. 执行业务逻辑                            │
│  5. cron_guard::fingerprint_update (新)    │  ← 成功后更新指纹
└────────────────────────────────────────────┘
```

### 3. 指纹存储

**格式：JSON 文件**（不用 SQLite，避免加新依赖）

**路径**：`~/.hermes/cron/fingerprints.json`（gitignored，同 jobs-state.json）

**结构**：
```json
{
  "version": 1,
  "fingerprints": {
    "crawl-01-midnight": {
      "file_sha256": "abc123...",
      "last_skipped": "2026-06-29T00:00:00+08:00",
      "last_executed": "2026-06-28T00:00:00+08:00",
      "skip_count": 5
    },
    "fusion-memory-l1-reindex": {
      "file_sha256": "def456...",
      ... 
    }
  }
}
```

### 4. 指纹粒度

**job 级别**（不是 task 级别）：

理由：
- ~60 个 no_agent job 中，绝大多数是"脚本内容不变 → 行为不变"的确定性脚本
- 少数 job（如 crawl 系列、scoring 系列）由外部数据驱动，但也做了"无输入变化"的检查
- job 级别实现简单、性能好（只需 sha256 一个脚本文件）
- 要升级到 task 级别时，JSON 结构容易扩展（加 `input_digest` 字段即可）

**指纹计算内容（可配）：**

| 模式 | 指纹计算方式 | 适用场景 |
|------|-------------|---------|
| `script-only` | sha256(wrapper_script_content) | 纯脚本、数据清理、备份 |
| `script+inputs` | sha256(script + input_files) | 爬虫、编译（依赖外部文件） |
| `external` | 调用 job 提供的自定义检查 | 特殊场景 |

初始版本只实现 `script-only` 模式，后续按需扩展。

### 5. 与现有的 cron 调度兼容性

**现有架构：**
- `cron/jobs.config.json` → gateway 调度 → 生成 no_agent wrapper shell script → 执行
- wrapper script source `cron_guard.sh` → `early_stamp` / `mem_preflight` → biz logic

**集成方式：** 在 `cron_guard.sh` 中新增两个函数：

```bash
# ──────────────────────────────────────────────────
# cron_guard::fingerprint_check — 输入指纹跳过
#   返回 0: 跳过（指纹匹配，输入未变）
#   返回 1: 不跳过（无指纹记录或输入已变）
# ──────────────────────────────────────────────────
cron_guard::fingerprint_check() {
  local _job_id="$1" _script_path="$2"
  local _fp_file="$HERMES_HOME/cron/fingerprints.json"
  local _new_hash; _new_hash="$(shasum -a 256 "$_script_path" | cut -d' ' -f1)"

  if [ ! -f "$_fp_file" ]; then
    echo '{"version":1,"fingerprints":{}}' > "$_fp_file"
    return 1  # 首次运行，不跳过
  fi

  local _old_hash
  _old_hash="$(python3 -c "
import json
data = json.load(open('$_fp_file'))
fp = data.get('fingerprints', {}).get('$_job_id', {})
print(fp.get('file_sha256', ''))
")"

  if [ -n "$_old_hash" ] && [ "$_old_hash" = "$_new_hash" ]; then
    # 指纹匹配 → 跳过
    local _skip_count
    _skip_count="$(python3 -c "
import json
data = json.load(open('$_fp_file'))
data['fingerprints']['$_job_id']['skip_count'] = data['fingerprints']['$_job_id'].get('skip_count', 0) + 1
data['fingerprints']['$_job_id']['last_skipped'] = \"\$(date -Iseconds)\"
json.dump(data, open('$_fp_file', 'w'))
")"
    return 0
  fi
  return 1
}

# ──────────────────────────────────────────────────
# cron_guard::fingerprint_update — 执行成功后更新指纹
# ──────────────────────────────────────────────────
cron_guard::fingerprint_update() {
  local _job_id="$1" _script_path="$2" _rc="$3"
  local _fp_file="$HERMES_HOME/cron/fingerprints.json"
  local _new_hash; _new_hash="$(shasum -a 256 "$_script_path" | cut -d' ' -f1)"

  if [ "$_rc" -ne 0 ]; then
    return  # 执行失败，不更新指纹（下次重试）
  fi

  python3 -c "
import json, datetime
data = json.load(open('$_fp_file'))
data['fingerprints']['$_job_id'] = {
  'file_sha256': '$_new_hash',
  'last_executed': datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
  'skip_count': data.get('fingerprints', {}).get('$_job_id', {}).get('skip_count', 0),
  'skip_count': data.get('fingerprints', {}).get('$_job_id', {}).get('skip_count', 0)
}
data['fingerprints']['$_job_id']['last_executed'] = data['fingerprints']['$_job_id'].get('last_executed', '')  # 保留旧值
data['fingerprints']['$_job_id']['file_sha256'] = '$_new_hash'
data['fingerprints']['$_job_id']['last_executed'] = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
json.dump(data, open('$_fp_file', 'w'), indent=2)
"
}
```

### 6. wrapper 使用方式（修改示意）

在包装脚本中，执行 biz 逻辑前插入指纹检查（以 crawl-01-midnight.sh 为例）：

```bash
# 在 source cron_guard.sh 之后、cmd_file 执行之前加入：

# === 指纹检查：脚本内容无变化则跳过 ===
if cron_guard::fingerprint_check "$JOB_ID" "${BASH_SOURCE[0]}"; then
  echo "[$(date -Iseconds)] 指纹匹配，脚本 $JOB_ID 无变化，跳过执行" >> "$run_log"
  exit 0
fi

# ... 原有 biz 逻辑 ...

# 执行成功后更新指纹
cron_guard::fingerprint_update "$JOB_ID" "${BASH_SOURCE[0]}" "$rc"
```

### 7. 对 ~60 个 jobs 的优先级排序

| 优先级 | job 类型 | 数量 | 指纹跳过收益 | 行动 |
|--------|---------|------|-------------|------|
| **P0** | 爬虫系列（crawl-01~05） | 5 | 高：外部数据源未更新时每天空跑 5 次 | 先加，P0 |
| **P0** | 后处理系列（postcrawl-refine-01~05） | 5 | 高：crawl 跳过时 refine 也应跳过 | 先加，P0 |
| **P1** | 定时维护（cleanup、retention、backup） | 7 | 中：每周/每日跑一次，耗时不长但可跳过 | 加 |
| **P1** | 索引/编译（reindex、fusion、wiki） | 8 | 中：输入源不变时完全无意义 | 加 |
| **P2** | 计算/评分（scoring、feedback、calibration） | 6 | 低：依赖外部数据，脚本变化不太频繁 | 加但优先级低 |
| **P2** | 转发/外部同步（huben-forward、dispatch） | 5 | 低：依赖外部状态 | 加但优先级低 |
| **P3** | Agent session jobs（agentTurn 类型） | ~20 | 不适用：依赖 LLM 输出，非确定性 | 不加指纹跳过 |

**合计可跳过：~31 个 jobs**（P0:10 + P1:15 + P2:6），占 no_agent 的 ~52%。

### 8. 落地步骤

```
Step 1: cron_guard.sh 新增 fingerprint_check / fingerprint_update 函数         0.5h
Step 2: 创建 cron/fingerprints.json 默认文件（空） + 加到 .gitignore            0.2h
Step 3: 修改 P0 的 10 个 wrapper 脚本（crawl 系列 + postcrawl_refine 系列）     1h
Step 4: 手动验证：触发一次跑通 → 改脚本内容 → 再触发应跑 → 不改内容再触发应跳过   0.5h
Step 5: 扩展 P1（15 个 wrapper 脚本）                                           1.5h
Step 6: 扩展 P2（6 个 wrapper 脚本）                                           0.5h
Step 7: 监控 skip_count，初期几天观察是否有误跳过                               长期
```

### 9. 工作量汇总

| 项目 | 预估 |
|------|------|
| cron_guard 新增指纹函数 | 0.5h |
| 指纹 JSON 存储 + gitignore | 0.2h |
| P0 10 个 wrapper 修改 | 1h |
| P1 15 个 wrapper 修改 | 1.5h |
| P2 6 个 wrapper 修改 | 0.5h |
| 验证 + 调试 | 1h |
| **合计** | **4.7h（核心 2h）** |

### 10. 验证方式

```bash
# 主动触发
hermes cron trigger crawl-01-midnight

# 查看指纹记录
cat ~/.hermes/cron/fingerprints.json | python3 -m json.tool

# 查看日志中有指纹跳过标记
grep "指纹匹配" ~/.hermes/logs/cron/no_agent/crawl-01-midnight_*.log

# 统计跳过率（运行几天后）
python3 -c "
import json
data = json.load(open('$HOME/.hermes/cron/fingerprints.json'))
for jid, fp in data['fingerprints'].items():
    skip = fp.get('skip_count', 0)
    last = fp.get('last_executed', 'N/A')
    print(f'{jid}: skip_count={skip}, last_executed={last}')
"
```

---

## 需要主公确认的关键决策点

### 方案 A

| # | 决策点 | 选项 | 建议 |
|---|--------|------|------|
| A1 | requires/ensures 格式 | (a) 数组字符串 `"类型:值"` ← 建议<br>(b) 对象 `{skill: ["..."]}`<br>(c) 不用 YAML 用单独文件 | (a) 最简单 |
| A2 | 强制执行等级 | (a) P0 级 lint warning ← 建议<br>(b) 强制 CI check<br>(c) 纯文档不强制 | (a) 温和渐进 |
| A3 | 首批试点 skill | (a) 主公指定 3-5 个<br>(b) 按 frontmatter 复杂度选 5 个<br>(c) 全量一次加 | (a) 或 (b) |
| A4 | 是否集成到 skill_view | (a) 是，展示在 skill_view 输出 ← 建议<br>(b) 否，只做索引 | (a) 价值最大 |

### 方案 B

| # | 决策点 | 选项 | 建议 |
|---|--------|------|------|
| B1 | 指纹模式 | (a) `script-only` ← 初版建议<br>(b) `script+inputs`（含配置文件） | (a) 先做最简单的 |
| B2 | P0 范围 | (a) crawl 5 + postcrawl 5 = 10 个 ← 建议<br>(b) 再加所有 P1 共 25 个 | (a) 先验证再扩展 |
| B3 | 存储格式 | (a) JSON ← 建议<br>(b) SQLite<br>(c) 直接写 git-ignored 文件 | (a) 零依赖 |
| B4 | 手动强制跳过旁路 | (a) 用 `--force` flag 跳过指纹 ← 建议<br>(b) 删指纹文件强跑 | (a) 生产友好 |
| B5 | 跳过日志级别 | (a) 静默（只写本地日志）← 建议<br>(b) 输出到 cron stdout（feishu 推送） | (a) 避免噪音 |

---

## 总结

| 方案 | 核心改动 | 预估工作量 | 静态分析独立 | 安全性 |
|------|---------|-----------|------------|-------|
| A: Frontmatter 接口 | 5 个核心 skill + lint 脚本 + 规范文档 | **4-6h** | ✅ | 零风险，未知字段静默忽略 |
| B: Cron 指纹跳过 | cron_guard + fingerprints.json + wrapper 修改 | **4.7h** | ✅ | 低风险，跳过逻辑不影响成功路径 |

**两方案可并行执行**，不互相依赖。

**总预估：8-11 小时**（核心部分各 2h，加上扩展和验证）。
