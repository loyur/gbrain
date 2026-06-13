# 系统性 Broken pipe 诊断：连续多 job 失败时的 Provider 层分析

> 适用于：2+ 个 cron job 同时报 `RuntimeError: [Errno 32] Broken pipe`，怀疑是 Provider 侧问题而非单个 job 的配置/脚本问题。

## 场景特征

| 特征 | 系统性 provider 问题 | 单个 job 问题 |
|------|---------------------|---------------|
| 影响范围 | 2+ 不相关 job 同时失败 | 仅 1 个 job 失败 |
| job 类型 | 都产生长格式 Markdown 报告 | 任意类型 |
| 时间分布 | 连续多轮 (≥2 轮) 同一失败 | 偶发，恢复后不再复现 |
| 失败信息 | 均为 `Broken pipe` | 可能不同 |
| 脚本本身 | 终端执行正常 | 终端执行也失败 |
| 故障窗口 | 跨小时持续 | 瞬时 |

## 诊断步骤

### 1. 收集故障模式

```python
# 从 jobs.json 提取近期失败 jobs 的时间线
import json
with open("~/.hermes/cron/jobs.json") as f:
    data = json.load(f)

# 关注: last_status 异常 且 last_error 含 Broken pipe
fails = []
for j in data.get("jobs", []):
    e = j.get("last_error") or ""
    if "Broken pipe" in e or "broken" in e.lower():
        fails.append({
            "name": j.get("name"),
            "id": j.get("id"),
            "time": str(j.get("last_run_at", ""))[:19],
            "status": j.get("last_status"),
        })
```

### 2. 检查历史趋势

查看 `~/.hermes/cron/output/<job-id>/` 下的历史产出文件，确认：

- 之前是否正常产出过详细报告（不是一直 Broken pipe）
- 首次出现 failure 的时间点
- 是否自某个时间点后全部失败（可能对应 provider 端变更/问题）

### 3. Provider 连通性快速验证

```bash
# 3a. 确认 provider API 端点可达（网络层正常）
curl -s -o /dev/null -w "HTTP %{http_code} %{time_total}s\n" \
  https://open.bigmodel.cn/api/paas/v4/chat/completions \
  --connect-timeout 10 --max-time 15

# 3b. 如果返回 401 (未授权) → API 可达，认证正常（401 说明到了后端）
# 如果超时/连接拒绝 → 网络层/Provider 端故障
```

### 4. 关联故障 job 的共性

排除单 job 故障后，检查共性：

| 维度 | 系统性问题指征 | 方法 |
|------|---------------|------|
| 输出长度 | 都产生较长 Markdown（>2K chars） | 查看过往成功产出篇幅 |
| 执行时段 | 集中在同一时间窗口 | 比对 `last_run_at` 时间戳 |
| Provider model | 都使用同一模型/provider | `hermes status` 查看当前 model |
| 会话周期 | 是否跨越了 gateway 重启 | 检查 gateway 启动时间 |

### 5. 与单 job Broken pipe 的诊断区别

```
单 job Broken pipe → 检查: pipe 基础设施 (| tee) → 转换 no_agent script
系统性 Broken pipe → 检查: Provider 稳定性 → 缩短输出/降级 fallback → 等待恢复
```

### 6. 决策产出

| 发现 | 报告行为 |
|------|---------|
| Provider 可达 + 连续 3+ 轮失败 | 报告 → 建议朱雀出方案（降级 provider/增加超时） |
| Provider 不可达（超时/拒绝） | 报告 → 强调 Provider 端问题，建议等待恢复 |
| 仅 1 个 job 失败 + 其他正常 | 参考 `cron-broken-pipe-fix-wiki-review-notify` 处理 |
| 昨日已报告 + 今日未改善 | 简短报告 → 标注"持续未恢复"，不重复同一诊断细节 |

## 实际案例（2026-06-13 周六）

**发现：** 凌晨时段 `cron-heal-watcher` 连续 3 轮 Broken pipe（00:09, 03:06, 06:10）
                                 + `rainevo-maintain` 本轮也 Broken pipe（06:17）

**诊断链：**
1. 影响 2 个无关 job → 排除单 job 配置问题
2. 两个 job 都产生长 Markdown 报告 → 猜测 provider 推理中段超时
3. 之前的 06-12 白天 cron-heal-watcher 曾成功产出（15:04 / 18:05 / 21:02）→ 非持续不可用
4. 凌晨时段首次出现失败 → 可能是夜间 Provider 端负载波动
5. Provider API 可达（284ms, 401）→ 网络层正常，排除断网
6. 结论：偶发 Provider 推理时连接断开，非配置/脚本/基础设施问题

**产出：** 报告了持续失败状态 + 今日周六排班 + 周日重要 job 预告。未重复跑诊断脚本（节省 token）。

## 相关文件

- `cron-broken-pipe-fix-wiki-review-notify-2026-06-12.md` — 单 job 的 broken pipe 修复（pipe 基础设施问题）
- `cron-health-report-compilation-pattern.md` — 健康报告编译通用流程
