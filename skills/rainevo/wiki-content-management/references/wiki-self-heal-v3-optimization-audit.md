# Wiki 自愈体系（v3）优化审计报告

> 审计日期：2026-07-08
> 对比基准：`scripts/cron/wiki_self_heal.py`（444行） + 约定中心 + 命名规则 v3 + SKILL.md 目录治理 + `config/wiki_classification.yaml`
> 版本：1.0

---

## 文件索引

| 文件 | 路径 |
|------|------|
| 自愈脚本 | `scripts/cron/wiki_self_heal.py` |
| 早间 wrapper | `scripts/cron/no_agent/wiki-self-heal-morning.sh` |
| 晚间 wrapper | `scripts/cron/no_agent/wiki-self-heal-evening.sh` |
| 约定中心 | `skills/rainevo/wiki-content-management/references/wiki-conventions-index.md` |
| 命名规则 v3 | `skills/rainevo/wiki-content-management/references/wiki-filename-conventions-v3.md` |
| cron 定义 | `cron/jobs.json`（job_id: `b401d9e448e6` / `c1d21faa467a`） |

---

## 一、覆盖盲区

### 1.1 macwiki 根目录非法文件检查缺失 — P1

约定中心 §2.1 规定根目录只能包含 `ai/` / `finance/` / `reading/` + `.git/` / `.obsidian/` / `hot.md` / `index.md` / `gbrain.yml`。脚本 step 1 只检查嵌套陷阱，不检查根目录白名单。

**修复**：在 `step_directory_heal()` 中增加 macwiki 根目录白名单检查。

### 1.2 frontmatter domain/category/status 白名单校验缺失 — P1

约定中心 §4.1-4.6 定义了：
- `domain` ∈ {finance, ai, reading}
- `category` ∈ 对应 domain 白名单
- `status` 需按映射表归一化

脚本 step 2 只修了 category 与父目录名不匹配，没校验白名单。

**修复**：从 `wiki_classification.yaml` 加载白名单，step 2 增加 domain→category 合法性检查。

### 1.3 每日信息汇总写入者约束无法检测 — P2

约定中心 §5.3（P0 规则）：`content-to-wiki` 禁止写入 `finance/每日信息汇总/{date}`，该页面由 cron 独占。脚本无检测。

**修复**：step 4 读取 frontmatter 的 `provenance.workflow` 检查。

---

## 二、硬编码漂移

### 2.1 `step_classification_heal()` 14 个目录硬编码 — P1

脚本 lines 233-236 硬编码了 14 个 finance 目录名。新增/删除板块需改 4 处（index.md / yaml / 脚本 / 约定文档）。

**修复**：改为运行时从 `wiki_classification.yaml` 的 `domain_categories` 动态加载。

### 2.2 `KNOWN_LEGACY_DIRS` 含死条目 — P2

`KNOWN_LEGACY_DIRS = {"DRG"}`，但文件系统上无 `DRG` 目录。建议清理。

### 2.3 `LAX_DIRS` 可自动推导 — P2

当前 20 个目录硬编码。可改为「不在 FILENAME_RULES / SKIP_PARENTS / KNOWN_LEGACY_DIRS 中的目录自动按 LAX 处理」。

---

## 三、效率/健壮性

### 3.1 incremental 模式基于 st_mtime 不精确 — P1

`_mode_file_filter()` 用 `stat().st_mtime` 判断当天文件。macOS st_mtime 只精确到秒，坚果云同步会刷新 mtime 导致误判。

**修复**：改用 git diff 或扩大时间窗口的"粗略当天"语义，定期全量兜底。

### 3.2 正则替换 category 不如 YAML 解析健壮 — P2

当前 `re.sub("^category: ...", content)` 可能误匹配 body 中的 `category:`。建议使用 `yaml.safe_load` 修改 frontmatter dict 再重新序列化。

---

## 四、cron 调度

### 4.1 21:00→21:20 自愈与编译窗口时差冲突 — P1

| 时间 | 任务 |
|------|------|
| 21:00 | 自愈-晚间 incremental |
| 21:20 | Wiki 增量路由编译 |

21:00 自愈修复的问题 20 分钟后被编译覆盖，产生告警噪音。

**修复**：将晚间自愈推迟到 **22:00**（22:20 全等级路由之后），或改为 **21:50**。

### 4.2 每日 2 次冗余 — 建议保留 full，移除或 dry-run incremental — P2

当前 09:00 full + 21:00 incremental。Incremental 因 mtime 不精确价值有限，可改为每周一次增量兜底 + 每日 full。

---

## 五、告警/报告机制

### 5.1 exit code 语义缺失修复通知 — P1

当前 exit 0 = 静默（即使修了 100 项），exit 2 = 告警（仅 error）。修复项不会被推送到飞书。

**修复**：引入 exit 1（有修复项无 error，推送修复摘要到飞书），修改 wrapper 相应处理。

### 5.2 报告 JSON 无 domain 维度的聚合 — P2

`self_heal_{date}_{mode}.json` 的 `steps` 按 step 类型统计，无 domain 分类。建议改为 `{(domain, step): count}`。

### 5.3 自愈日志无轮转 — P2

每次运行产生 `logs/cron/no_agent/wiki-self-heal-*.log`。建议 wrapper 末尾保留最近 7 天日志。

---

## 六、当前已确认合规项（无漂移）

- FILENAME_RULES 14 个严格目录 ← 与约定中心 §3.1 完全一致 ✅
- LAX_DIRS 20 个宽松目录 ← 与约定中心 §3.2 完全一致 ✅
- 文件系统 3 域 33 个目录 ← 与 index.md 逐一核对一致 ✅
