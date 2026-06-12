# Cron `agentId` 装饰性路由根因验证（2026-06-12）

## 背景

`huben-forward-regular`（虎贲发帖-常规轮）cron job 连续两天（6/11、6/12）路由异常：
- `agentId: "qinglong"` — 应走青龙 profile
- 实际始终落到 **main/default profile（大象）** 执行
- `last_status: "ok"` 但目标 shell 脚本从未运行

6/11 首次发现，6/12 07:00 人工兜底执行一次后，09/11/13/15 四轮**再次失效**——09:00 起大象输出的全是系统状态报告或 `[SILENT]`，无转发结果。

## 证据链

### 日志文件无更新

```bash
ls -la ~/.hermes/logs/system_crontab/huben-forward-regular.log
# 最新修改时间：6月11日 22:49 — 今天没有任何新日志追加
```

### Cron output 内容为空转

```bash
ls -lt ~/.hermes/cron/output/huben-forward-regular/
# 6/12 07:03 ✅ "204条"（人工兜底那次，真实执行）
# 6/12 09:03 ❌ 系统状态报告（不是转发结果）
# 6/12 11:07 ❌ [SILENT]
# 6/12 13:07 ❌ [SILENT]
# 6/12 15:01 ❌ [SILENT]
```

### Jobs.json 配置正确但路由无效

```json
{
  "id": "huben-forward-regular",
  "agentId": "qinglong",
  "payload": {
    "kind": "agentTurn",
    "message": "确定性 cron 执行任务。只调用 exec 工具运行 shell 命令..."
  }
}
```

## 代码级根因

在 `cron/scheduler.py` 的 `run_job()` 函数中（L1579-L1595）：

```python
# 固定从 main profile 加载 config.yaml
_cfg_path = str(_get_hermes_home() / "config.yaml")
with open(_cfg_path, encoding="utf-8") as _f:
    _cfg = yaml.safe_load(_f) or {}

# agentId 从构造 AIAgent 到 config 加载从未被读取
```

scheduler 的整个 LLM agent 路径（L1418-1785）——包括 model 选择、provider 路由、toolsets 解析、credentials、MCP 初始化——都只依赖这个 `_cfg`（main profile config）。`job.get("agentId")` 从未被任何地方读取用于 profile 切换。

## 影响范围

所有 legacy 格式（`agentId` + `payload.kind: "agentTurn"`）的 cron job 如果 `agentId` 不为 `main`，均受影响：

| Job | agentId | 表现 |
|-----|---------|------|
| huben-forward-regular | qinglong | 6/11 全轮空跑，6/12 仅 07:00 人工兜底成功 |
| huben-forward-final | qinglong | 运行正常（可能因为 23:00 末轮无调度冲突） |
| wiki-route-22-20-final | xuanwu | 同样路由到 main，虚假正常 |
| cron-heal-watcher | xuanwu | 同样路由到 main |

## 修复路径

### 方案 A：scheduler 代码修复（根治）

在 `run_job()` 的 config 加载段（L1582-L1595）后，增加 profile 感知逻辑：

```python
_profile_id = (job.get("agentId") or "").strip().lower()
if _profile_id and _profile_id not in ("main", "default", ""):
    _profile_cfg_path = _get_hermes_home() / "profiles" / _profile_id / "config.yaml"
    if _profile_cfg_path.exists():
        # 深合并 profile config 到 _cfg 上
        # profile config 是 override-only（providers 等仍来自 main config）
```

注意：profile config 只有 override 字段（model、agent.disabled_toolsets、memory），没有 `providers` 段。所以需要**深合并**到 main config 上，而非完全替换。

### 方案 B：no_agent 模式（完全绕过）

对纯 shell 脚本的 cron job，重建为 `no_agent=True` + `script` 模式。scheduler 的 `no_agent` 路径（L1333-L1416）跳过了所有 agent 构造和 config 加载，直接运行脚本，彻底规避路由问题。

```python
cronjob(action="create",
    schedule="0 7-21/2 * * *",
    script="/absolute/path/to/script.sh",
    no_agent=True)
```

优点：零 token 开销、无路由依赖、无 LLM 幻觉风险
缺点：只适用于确定性脚本（无 LLM 推理需求）

## 诊断速查

```python
# 检查 scheduler.py 的 config 加载路径（确认 agentId 是否被读取）
grep -n "agentId\|agent_id" ~/.hermes/hermes-agent/cron/scheduler.py
# 结果为空 — 整个 scheduler 不处理 agentId

# 验证当前 job 的 agentId 配置
python3 -c "
import json
data = json.load(open('/Users/loyuruan/.hermes/cron/jobs.json'))
for j in data.get('jobs', []):
    if 'huben' in j.get('id','').lower():
        print(f\"{j['id']}: agentId={j['agentId']}, last_status={j.get('last_status')}\")
"

# 比对真实产出物（log 文件时间戳 vs last_status）
ls -la ~/.hermes/logs/system_crontab/huben-forward-*.log
```
