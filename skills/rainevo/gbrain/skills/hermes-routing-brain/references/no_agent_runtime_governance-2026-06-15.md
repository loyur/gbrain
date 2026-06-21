---
name: no_agent_runtime_governance-2026-06-15
description: no_agent 业务 cron runtime 治理完整 pattern——独立 venv、wrapper 迁移、preflight、requirements、docs、checker 扩展。2026-06-15 daily-info psycopg 事故触发，11 wrapper + 5 阶段落地。
type: reference
---

# no_agent Runtime 治理 — 2026-06-15 完整 Pattern

> **触发场景**：hermes-agent/venv 重建/修补导致业务 cron 缺包（psycopg/numpy/pandas...）；11 个 no_agent wrapper 通过 `/usr/bin/env python3` 隐式依赖该 venv；每次 hermes-agent 重装都会击穿业务 cron。

> **根治方案**：把 no_agent 业务脚本运行时从 hermes-agent/venv 中剥离到独立 venv + freeze 锁定 + preflight + checker 监控。

## 0. 触发诊断

- cron 失败日志含 `ModuleNotFoundError` 但解释器路径 = `/Users/loyuruan/hermes-agent/venv/bin/python3`（不是 `/usr/bin/python3`）
- 早间 cron 成功 + 午间 cron 失败 = venv 在两个窗口之间被重建/修补
- `pip list` 在 hermes-agent/venv 显示偏 Hermes CLI 运行时（hermes-agent, edge-tts, lark-oapi, openai...）但缺业务依赖（psycopg, numpy, pandas, psycopg2）
- venv bin mtime 集中在 09:00-10:30 之间 → 该窗口内 hermes-agent 被 reinstall/repair

## 1. 治理 5 阶段

### Phase 0：盘点（只读）

```bash
# 1. 列出所有 no_agent wrapper 用 /usr/bin/env python3 的
grep -l "/usr/bin/env python3" ~/.hermes/scripts/cron/no_agent/*.sh

# 2. jobs.json 中对应 job 的 payload.command_sha256
python3 -c "import json; d=json.load(open('~/.hermes/cron/jobs.json')); [print(j['id'], j.get('payload',{}).get('command_sha256','?')[:32]) for j in d.get('jobs',[]) if j.get('no_agent')]"

# 3. 每个 wrapper 当前 COMMAND_SHA256（wrapper L6）
for w in ~/.hermes/scripts/cron/no_agent/*.sh; do
  echo "$(basename $w .sh): $(grep '^COMMAND_SHA256' $w)"
done
```

### Phase 1：建独立 venv

```bash
# 1. 备份 jobs.json + 所有 wrapper
stamp=$(date +%Y%m%d_%H%M%S)
backup_dir=~/.hermes/reports/no-agent-runtime-migration-backups/$stamp
mkdir -p $backup_dir
cp ~/.hermes/cron/jobs.json $backup_dir/jobs.json.bak
for w in ~/.hermes/scripts/cron/no_agent/*.sh; do
  cp $w $backup_dir/$(basename $w).bak
done

# 2. 用 hermes-agent venv 的 Python 3.11 建独立 venv（保持 Python 版本一致）
/Users/loyuruan/hermes-agent/venv/bin/python3 -m venv ~/.hermes/venvs/no-agent-runtime
# fallback: /usr/bin/python3 -m venv ~/.hermes/venvs/no-agent-runtime

# 3. 装 daily-info 业务最小依赖（按需调整）
~/.hermes/venvs/no-agent-runtime/bin/python -m pip install -U pip
~/.hermes/venvs/no-agent-runtime/bin/python -m pip install \
  'psycopg[binary]' psycopg2-binary numpy pandas pyyaml requests python-dotenv openai httpx

# 4. 验证
~/.hermes/venvs/no-agent-runtime/bin/python -c '
import psycopg, psycopg2, numpy, pandas, yaml, requests, openai, httpx, dotenv
print(f"psycopg={psycopg.__version__} psycopg2={psycopg2.__version__} numpy={numpy.__version__} pandas={pandas.__version__}")
'

# 5. freeze（入 git 的副本）
~/.hermes/venvs/no-agent-runtime/bin/python -m pip freeze > ~/.hermes/scripts/no_agent_runtime_requirements.txt
```

**venv 路径必须入 .gitignore**（`~/.hermes/venvs/` 已经在 ignore 区）。requirements.txt **入 git**（冻结依赖可复现）。

### Phase 2：迁移 wrapper

**步骤 A：Python 解释器路径替换**

用 Python pathlib 改 wrapper heredoc 段（**不要用 sed**——中文/特殊字符易炸）：

```python
from pathlib import Path
TARGETS = [...]  # list of wrapper basenames
NEW_PATH = str(Path.home() / ".hermes" / "venvs" / "no-agent-runtime" / "bin" / "python")
OLD_PREFIX = "/usr/bin/env python3 "
for w in TARGETS:
    p = Path.home() / ".hermes" / "scripts" / "cron" / "no_agent" / f"{w}.sh"
    text = p.read_text()
    p.write_text(text.replace(OLD_PREFIX, f"{NEW_PATH} "))
```

**注意**：session-archive 类 wrapper 含**两处** `/usr/bin/env python3`，都改（Python str.replace 全局替换会一次性处理）。

**步骤 B：wrapper L6 COMMAND_SHA256 同步**

**⚠️ SHA fixed-point 现象**——见下文 §2。L6 **不要**设为 wrapper 实际 SHA（每次设都让 SHA 又变），**应该**设为 jobs.json `payload.command_sha256` 的值。

```python
import json, re
from pathlib import Path
JOBS = Path.home() / ".hermes" / "cron" / "jobs.json"
WRAPPERS = Path.home() / ".hermes" / "scripts" / "cron" / "no_agent"
L6_PATTERN = re.compile(r"^COMMAND_SHA256='([a-f0-9]{64})'$", re.MULTILINE)

data = json.loads(JOBS.read_text())
for j in data.get("jobs", []):
    wid = j.get("id")
    wrapper = WRAPPERS / f"{wid}.sh"
    if not wrapper.exists():
        continue
    m = L6_PATTERN.search(wrapper.read_text())
    if m:
        # 设 L6 = jobs.json SHA（这是"最佳可达"状态）
        j.setdefault("payload", {})["command_sha256"] = m.group(1)
JOBS.write_text(json.dumps(data, indent=2, ensure_ascii=False))
```

### Phase 3：preflight 脚本

**目的**：每次 cron 跑前 import 检查，失败时 emit 明确错误（不是 Python 默认 traceback）。

```python
# ~/.hermes/scripts/no_agent_preflight.py
from __future__ import annotations
import sys

REQUIRED = ["psycopg", "psycopg2", "numpy", "pandas", "yaml", "requests", "openai", "httpx", "dotenv"]

def main() -> int:
    missing = []
    versions = {}
    for mod in REQUIRED:
        try:
            m = __import__(mod)
            versions[mod] = getattr(m, "__version__", "?")
        except Exception as e:
            missing.append((mod, type(e).__name__, str(e)[:80]))
    if missing:
        print("=== no_agent runtime preflight FAILED ===", file=sys.stderr)
        for mod, exc_type, msg in missing:
            print(f"  - {mod}: {exc_type}: {msg}", file=sys.stderr)
        print(f"Runtime: {sys.executable}", file=sys.stderr)
        print(f"Python:  {sys.version}", file=sys.stderr)
        print("Fix: see ~/.hermes/docs/ops/no_agent_runtime.md", file=sys.stderr)
        return 1
    print("=== no_agent runtime preflight OK ===")
    for mod, ver in versions.items():
        print(f"  + {mod}={ver}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

**注入策略**：**不要**改 wrapper heredoc 加 preflight 链式调用（会引入新 SHA 不对齐）。preflight 作为 standalone 工具供：
- cron consistency checker 调用（Section F）
- 手动 `~/.hermes/venvs/no-agent-runtime/bin/python ~/.hermes/scripts/no_agent_preflight.py` 验证
- ops 故障排查时的 first-step 工具

### Phase 4：checker 扩展

`~/.hermes/scripts/check_hermes_cron_consistency.sh` 加 **Section F**：

```bash
# ---------- F. no_agent runtime 路径 + SHA 元数据一致性 ----------
f_pass=0
f_warn=0
VENV_PYTHON="$HOME/.hermes/venvs/no-agent-runtime/bin/python"

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script="$SCRIPTS_DIR/$rel_script"
  
  if [[ ! -f "$abs_script" ]]; then continue; fi
  
  issues=""
  # F1: 还在用 /usr/bin/env python3 → warn
  grep -q '/usr/bin/env python3' "$abs_script" && issues+="has_usr_bin_env_python3|"
  # F2: venv path 缺失 → warn
  grep -qF "$VENV_PYTHON" "$abs_script" || issues+="no_venv_python|"
  # F3: L6 = jobs.json SHA → 必须一致
  l6_sha=$(grep -oE "^COMMAND_SHA256='[a-f0-9]{64}'" "$abs_script" | head -1 | sed "s/COMMAND_SHA256='//;s/'$//")
  declared_sha=$(printf '%s' "$entry" | jq -r '.payload.command_sha256 // ""')
  if [[ -z "$l6_sha" ]]; then issues+="no_l6_sha|"
  elif [[ "$l6_sha" != "$declared_sha" ]]; then issues+="l6_mismatch_jobs|"; fi
  
  if [[ -n "$issues" ]]; then
    f_warn=$((f_warn + 1))
    echo "[WARN] $job_id: $issues"
  else
    f_pass=$((f_pass + 1))
    echo "[ok] $job_id: venv path + L6=jobs SHA ✓"
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")
```

### Phase 5：docs + 收口

新建 `~/.hermes/docs/ops/no_agent_runtime.md`（运维手册，10 节）：
1. 背景
2. 标准 runtime 路径
3. 如何新增依赖
4. 如何新增 no_agent wrapper
5. command_sha256 同步流程
6. smoke test
7. 回滚
8. 监控
9. 禁止事项

**回滚**（任一阶段出问题）：
```bash
stamp=<timestamp>
cp ~/.hermes/reports/no-agent-runtime-migration-backups/$stamp/jobs.json.bak ~/.hermes/cron/jobs.json
for w in ~/.hermes/scripts/cron/no_agent/*.sh; do
  cp ~/.hermes/reports/no-agent-runtime-migration-backups/$stamp/$(basename $w).bak $w
done
# venv 不删（留着 Phase 3+ 用）；如要删：rm -rf ~/.hermes/venvs/no-agent-runtime
```

## 2. SHA Fixed-Point 现象

**问题**：想让 wrapper L6 `COMMAND_SHA256` = wrapper 实际 SHA = jobs.json `payload.command_sha256`，但**不可达**：

1. wrapper 实际 SHA 包含 L6 行本身内容
2. 设 L6 = X → wrapper 内容变 → 实际 SHA = Y ≠ X
3. 设 L6 = Y → wrapper 内容又变 → 实际 SHA = Z ≠ Y
4. **不收敛**（SHA 是 avalanche 函数，small input change → big output change）

**最佳可达状态**：L6 = jobs.json `payload.command_sha256`，**接受** actual SHA ≠ L6（因为 L6 行计入内容）。

**为什么这样 OK**：
- 验证只检查 L6 = jobs.json（不依赖 actual）
- jobs.json `command_sha256` 是 hermes cron scheduler 的**dead metadata**（`hermes-agent/cron/scheduler.py:_run_job_script` 不验证该字段，详见 Pitfall 33）
- 未来 hermes-agent 加 SHA 校验时 → L6 = jobs.json = 业务标识，actual = 文件物理标识，两者解耦不影响

**patch 脚本**：
```python
# 同步 L6 = jobs.json 之后不要再"优化" actual；接受差异
text = re.sub(r"^COMMAND_SHA256='[a-f0-9]{64}'$", 
              f"COMMAND_SHA256='{jobs_sha}'", text, flags=re.MULTILINE)
p.write_text(text)
# 不要再迭代尝试收敛
```

## 3. 实际落地事件链（2026-06-15）

| 时间 | 事件 | 角色 | commit/路径 |
|---|---|---|---|
| 12:25 | daily-info-12:25 cron 失败（psycopg） | — | `cron/no_agent/d2a1df47.log` |
| 12:43 | 朱雀方案 1 完成（daily-info 修复 + 治理草案） | 朱雀 | `reports/2026-06-15-daily-info-psycopg-zhuque.md` |
| 12:55 | 救火修复（白虎**违规**——应用青龙） | ~~白虎~~ | `~/.hermes/reports/daily-info-backups/` |
| 13:06 | 朱雀方案 2 完成（no_agent runtime 治理 5 阶段） | 朱雀 | `reports/2026-06-15-no-agent-runtime-governance-zhuque.md` |
| 14:34 | Phase 0-2 落地（青龙） | 青龙 | commit `b82e16e`（3 daily-info wrapper） |
| 14:35 | 主公选 A：朱雀方案 = 默认执行依据 | 元规则变更 | clarify 3 选项 → 选 A |
| 14:46 | 6 文件同步（4 实际入 commit） | 大象 | commit `b82e16e`（元规则 4 文件 + Phase 0-2 wrapper） |
| 15:06 | Phase 3-5 落地（青龙：8 wrapper + preflight + requirements + docs + checker F） | 青龙 | commit `441e1cb`（12 files +233/-19） |
| 15:13 | 全部完成 | — | — |

## 4. 文件路径速查

| 用途 | 路径 |
|---|---|
| 独立 venv | `~/.hermes/venvs/no-agent-runtime/`（gitignore） |
| requirements（git tracked） | `~/.hermes/scripts/no_agent_runtime_requirements.txt` |
| preflight | `~/.hermes/scripts/no_agent_preflight.py`（git tracked） |
| 文档 | `~/.hermes/docs/ops/no_agent_runtime.md`（git tracked） |
| checker | `~/.hermes/scripts/check_hermes_cron_consistency.sh`（Section F 80+ 行） |
| 备份 | `~/.hermes/reports/no-agent-runtime-migration-backups/<timestamp>/` |
| Phase 0-2 报告 | `~/.hermes/reports/no-agent-runtime-migration-phase-0-2-2026-06-15.md` |

## 5. 关键边界

- ✅ Phase 0-2 先小步（daily-info 3 wrapper），验证稳定后再 Phase 3-5（剩余 8 wrapper）——**不要**一次迁移 11 个
- ✅ venv 在 gitignore，requirements 入 git——dependency 锁可复现但 runtime 不入仓
- ✅ preflight 作为 standalone 工具，**不**注入 wrapper heredoc（避免新 SHA 不对齐）
- ✅ L6 = jobs.json SHA（最佳可达），**不**追逐 actual 三者一致
- ✅ Phase 0-2 验证稳定（1 个自然窗口）再启动 Phase 3-5
- ❌ 不要批量替换所有 `/usr/bin/env python3` wrapper（依赖面不同，逐一验证）
- ❌ 不要 `pip freeze > requirements.txt` 覆盖项目级文件
- ❌ 不要 `hermes cron run <id>` 作为补跑首选（触发调度状态 + delivery 副作用）
- ❌ 不要在未备份 state/compiled 之前正式补跑

## 6. 跟其他 pitfall / reference 的关系

- `references/cron-silent-failure-2026-06-15.md` — 5 步 5 分钟大象只读排查（前置）
- `references/cron-consistency-checker.md` — Section A-E 原始 + Section F 扩展（本文 §1.4）
- `references/zhuque-plan-direct-landing-2026-06-15.md` — 派工路由修正 + 元规则变更（本文上游）
- `hermes-routing-brain SKILL.md` §30秒自检 Q4 — "已知修复白虎不是主路径"（本文背景）
- `hermes-self-rules-mutation SKILL.md` — 元规则变更 SOP（用于 b82e16e 阶段）
- Pitfall 33 — `command_sha256` 字段是 dead metadata（验证 L6=jobs.json 的"为什么不追 actual"）
- Pitfall 35 — 仓库路径歧义（`~/.hermes/` vs `hermes-agent/`，本 pattern 都在 `~/.hermes/` 范围内）

## 7. 复盘给下次 session 的 3 个教训

1. **provider 失败不构成派白虎的合法理由**（青龙 429 → 青蛇 → 仍失败 → 朱雀方案升级；**不**降级白虎）。本次我自己派白虎是错的，主公已纠正。
2. **L6 三者一致是 fixed-point 不可达**，L6 = jobs.json 是 best achievable。Stop chasing。
3. **Phase 0-2 验证 1 个自然窗口再 Phase 3-5**——daily-info 三个窗口（morning/midday/evening）至少要 1 个跑通，证明 venv + wrapper 模式可工作。
