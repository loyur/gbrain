# Cron agentId 路由修复 — commit 09795fb (2026-06-12)

## 问题

`cron/scheduler.py` 的 `run_job()` 固定加载 `~/.hermes/config.yaml`（main profile），完全忽略 job 配置中的 `agentId` 字段。所有 `agentTurn` 类型 cron job 都在 main profile 执行。

## 影响

- `huben-forward-regular`（agentId: qinglong）：6/12 全天 7/9/11/13/15 五轮转发全部空跑
- `huben-forward-final`（agentId: qinglong）：6/11 23:00 幸运跑完（手动兜底）
- 其他配了非 main agentId 的 agentTurn job 均受影响

## 修复

Commit: `09795fb fix(cron): honor agentId profile routing in scheduler`

### 改动 1: `_deep_merge()` 辅助函数 (L230-244)

```python
def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively deep-merge two dicts; override values win over base."""
    result = base.copy()
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result
```

### 改动 2: profile `.env` 加载 (L1586-1594)

在主 `.env` 加载后，如果 `agentId` 非空且非 main，额外加载 `profiles/<agentId>/.env`：

```python
agent_id = job.get("agentId", "").strip()
if agent_id and agent_id != "main":
    profile_env = _get_hermes_home() / "profiles" / agent_id / ".env"
    if profile_env.exists():
        load_dotenv(str(profile_env), override=True, encoding="utf-8")
```

### 改动 3: profile `config.yaml` 覆写 (L1618-1639)

在主 config 加载展开后，如果 agentId 非空且非 main，加载 profile config 并深合并：

```python
if agent_id and agent_id != "main":
    profile_cfg_path = _get_hermes_home() / "profiles" / agent_id / "config.yaml"
    if profile_cfg_path.exists():
        with open(profile_cfg_path, encoding="utf-8") as _pf:
            profile_cfg = yaml.safe_load(_pf) or {}
        profile_cfg = _expand_env_vars(profile_cfg)
        _cfg = _deep_merge(_cfg, profile_cfg)
```

## 验证

- `_deep_merge` 单元冒烟：基础合并、覆盖、嵌套合并、无副作用、profile 场景 — 全部通过
- pytest `tests/cron/test_scheduler.py`: 133 passed, 0 failed
- 实际验证需 `hermes gateway restart` 后观察 17:00 轮次

## 生效条件

Gateway 必须重启（`hermes gateway restart`）——scheduler 代码在 gateway 进程内运行，不重启则仍用旧代码。
