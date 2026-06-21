# cron unified-upgrader `smoke_cmd` 字段当 shell 命令执行 — 完整诊断与修复模板

> 2026-06-20 12:00 巡检首命中。青龙(qinglong) PID 56516 修复中（session `proc_48f1338b2bad`）。完整 brief 见 `cron/output/cron-heal-watcher/brief_unified-upgrader-weekly_smk-cmd.md`。

## 1. 症状 fingerprint

jobs.json `last_error` 同时含以下三点 → 100% 命中本陷阱：

1. `Script exited with code 2`
2. `rc=127`
3. stderr 多行 `/bin/sh: <word>: command not found`（典型 `<word>` ∈ `{plugin, paths, exist, active, switched, not}`）

实际命中样本（2026-06-20 07:05:19 跑出来的）：

```
[understand-anything-candidate] ...
  → update (smoke_failed): rc=127, out=, err=/bin/sh: plugin: command not found
/bin/sh: active: command not found

=== Summary ===
Total: 31
Updated: 4 (smallcode / codegraph / opencode / claude-code)
Failed: 1 (understand-anything-candidate)
Rolled back: 1   ← ⚠️ 副作用：把已成功的 4 个 npm 组件一并回滚
Rollback failed: 0

ERROR: unified-upgrader exited with rc=2
```

`Rolled back: 1` 是关键信号 — smoke 失败触发了 batch rollback，已成功更新的组件被牵连。

## 2. 根因分析链

```
[wrapper] bash scripts/cron/unified-upgrader-weekly.sh
   └─→ python3 skills/unified-upgrader/cli.py run --all
         └─→ run_smoke(comp)
               ├─ smoke_cmd = comp.get("smoke_cmd", "")   # 拿到 registry 里的字段值
               └─ run_cmd(smoke_cmd, timeout=30)          # ⚠️ 直接当 shell 命令执行

# skills/unified-upgrader/registry.yaml
- name: understand-anything-candidate
  smoke_cmd: "plugin paths exist; active not switched"     # ❌ 注释文字，不是命令

# shell 解析：分号分隔 → 'plugin' / 'paths' / 'active' / 'exist' 都被当命令
# → 全部 rc=127 → smoke failed → cli 触发 batch rollback → wrapper exit 2
```

`cli.py:run_smoke()` 只有两个 short-circuit：

```python
if not smoke_cmd or smoke_cmd in ("n/a", ""):
    return True, "no smoke test defined"
```

英文短语 `"plugin paths exist; active not switched"` 既非空也不在白名单 → 直接 `run_cmd` 喂给 shell → 全军覆没。

## 3. 诊断步骤（可复用）

```bash
# Step 1: 在 jobs.json / cron output 中找 fingerprint
rg 'rc=127' /Users/loyuruan/.hermes/cron/output/<job-id>/*.md
rg 'command not found' /Users/loyuruan/.hermes/cron/output/<job-id>/*.md

# Step 2: 追到 wrapper 调用的 cli.py
grep -A 5 'run_smoke\|smoke_cmd' /Users/loyuruan/.hermes/skills/<skill>/cli.py

# Step 3: 列出可疑 smoke_cmd 字段值
rg -B1 'smoke_cmd:\s*"[^"\\$]*\s+[^"\\$]*"' /Users/loyuruan/.hermes/skills/<skill>/registry.yaml
# 多词短语（"word word word"）是嫌疑犯；正常命令如 "<tool> --version" 是单 token

# Step 4: 手动跑一下看是否真的不是合法命令
bash -c 'plugin paths exist; active not switched' ; echo "rc=$?"
# 期望：rc=127，与 last_error 完全一致
```

## 4. 修复模板

### 4a. 完整可执行 smoke_cmd（推荐 — 真正验证 fast-forward + active 未切换）

`~/.understand-anything/` 实际结构：
- `~/.understand-anything/candidate/repo/` — candidate 仓库（被 update_cmd 操作）
- `~/.understand-anything/repo/` — active 仓库（symlink 或独立 checkout，不应被切换）

替换 yaml 字段：

```yaml
- name: understand-anything-candidate
  smoke_cmd: '[ -d ~/.understand-anything/candidate/repo/.git ] && [ "$(git -C ~/.understand-anything/candidate/repo rev-parse HEAD 2>/dev/null)" = "$(git -C ~/.understand-anything/candidate/repo rev-parse origin/HEAD 2>/dev/null)" ] && ( [ ! -e ~/.understand-anything/repo ] || [ ! -L ~/.understand-anything/repo ] || [ "$(readlink ~/.understand-anything/repo)" != "$(readlink ~/.understand-anything/candidate/repo 2>/dev/null)" ] )'
```

读法：candidate 仓库 .git 存在 → HEAD == origin/HEAD（fast-forward 成功）→ active 是普通目录 OR 是 symlink 但指向不同于 candidate（即 active 没被切换）。

### 4b. 最小合规修复（不写测试，直接跳过）

cli.py 已有短路：把字段值改成 `"n/a"` 即可跳过 smoke test：

```yaml
- name: understand-anything-candidate
  smoke_cmd: "n/a"
```

⚠️ 这只是合规短路，跳过了真正的 smoke 验证；如果需要保留 smoke 测试，用 4a。

### 4c. 不要做的事

- ❌ 不要扩到改 `cli.py` 的 `run_smoke()` 加 lint（过度工程，跨多个组件的统一规则另议）
- ❌ 不要把字段值改成 `"true"`（shell 中 `true` 是合法命令，但意义是"永远通过"，失去 smoke 价值）
- ❌ 不要顺手改其他组件的 `smoke_cmd`（扩大改动面，可能引入新 bug）
- ❌ 不要去 `~/.understand-anything/` 实际数据写测试数据（污染现场）

## 5. 验证步骤（fresh verification）

### 5a. 单组件 smoke 验证

```bash
cd /Users/loyuruan/.hermes
python3 skills/unified-upgrader/cli.py run --component understand-anything-candidate
# 期望：smoke ok，rc=0
```

### 5b. 全量 dry-run 验证（避免 batch rollback 副作用）

```bash
HERMES_CRON_DRY_RUN=1 bash scripts/cron/unified-upgrader-weekly.sh
# 期望：exit_code=0；report 显示 31 组件全部 ok 或 check-only
```

### 5c. review gate（限定单文件 scope）

```bash
CODEX_REVIEW_PATHS='skills/unified-upgrader/registry.yaml' bash scripts/review_gate.sh
```

`CODEX_REVIEW_PATHS` 隔离 working tree 中无关未提交改动（本次 profiles/baihu/config.yaml / skills/devops/hermes-cron-ops/SKILL.md / skills/local-imports/auto-evolution/SKILL.md）。

### 5d. 提交

```bash
git add skills/unified-upgrader/registry.yaml
git commit -m "fix(self-heal): unified-upgrader-weekly understand-anything-candidate smoke_cmd"
```

## 6. 跨组件批量排查命令

如果发现多个组件的 smoke_cmd 都有问题，一次性扫出来：

```bash
cd /Users/loyuruan/.hermes
for f in skills/*/registry.yaml; do
  echo "=== $f ==="
  rg 'smoke_cmd:\s*"[^"\\$]*\s+[^"\\$]*\s+[^"\\$]*"' "$f" || echo "  (none)"
done
```

匹配规则：字段值包含 ≥3 个空格分隔的英文 token（典型短语模式）。单 token 命令（如 `"hermes --version"`、`"claude --version"`）都是合规的。

## 7. batch rollback 副作用（独立教训）

`cli.py` 在单组件 smoke 失败时触发**整个 batch rollback**，已成功更新的 npm 组件被回滚。这是 unified-upgrader cli 的设计选择，但副作用是：

- smoke 字段坏 → 1 个组件 smoke 失败 → 4 个组件白更新
- 修 smoke_cmd 是单文件、单行改动 → 修完后下次 batch 全跑通
- **不要在修 smoke_cmd 时顺手改 cli.py 的 rollback 策略**（扩大改动面）

如果未来需要"单组件失败不影响其他组件"，那是 cli.py 的架构改造（per-component rollback），单独立 brief 处理。

## 8. dedup 校验

- ✅ Type A（fix commit post-failure）：本次为 NEW，无历史 fix commit → 不命中 Type A
- ✅ Type B（jobs.json 经验性修正）：本次是 cli 代码问题，不是 jobs.json 配置 → 不命中 Type B
- ✅ Type C（首次调度未到）：本次有 last_run_at（今天 07:05）→ 不命中 Type C
- 派工去重检查通过，可直接派青龙修复

## 9. 实战时间线（2026-06-20）

| 时刻 | 事件 |
|---|---|
| 07:00:24 | unified-upgrader-weekly wrapper 启动 |
| 07:05:19 | smoke_failed rc=127，batch rollback 触发，wrapper exit 2 |
| 07:05 | jobs.json `last_status=error`，runner 写回 |
| 12:00 | cron-heal-watcher 12h 巡检命中 NEW error |
| 12:00 | 派青龙 qinglong PID 56516 session proc_48f1338b2bad |
| 待 | 青龙回传 DONE + commit hash |
| 2026-06-27 07:00 | 下次 wrapper 验证窗口（每周六） |

## 10. 关联 skill / 文件

- skill: `devops/hermes-cron-health-watcher/SKILL.md`（本 skill）
- 上游 cli: `skills/unified-upgrader/cli.py:run_smoke()`
- registry: `skills/unified-upgrader/registry.yaml:understand-anything-candidate`
- wrapper: `scripts/cron/unified-upgrader-weekly.sh`
- job: `cron/jobs.json:id=unified-upgrader-weekly`
- brief: `cron/output/cron-heal-watcher/brief_unified-upgrader-weekly_smk-cmd.md`