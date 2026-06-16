# Huben Forward Final — 14400s 超时事件参考（2026-06-16）

## 症状

`huben-forward-final` cron job 在 2026-06-15 23:00 触发后，运行 6h11m（22277s）才完成 444 条转发，远超 cron 外层 14400s（4h）上限。

- jobs.json 记录 `last_status=error`、`last_run_at=2026-06-16T03:00:28`（精确 4h 整）
- 子进程未被 kill，继续运行到 6h11m 才自然结束，最终落盘 `status: partial_failure`
- **可观测性破坏**：jobs.json 记 error 但实际帖子已发完；监控/告警与实际状态不一致

## 根因

`forward_zsjx_to_huben.py` `main()` 在 drain-all 模式下三重防护缺失：

| 防护层 | 缺失项 | 后果 |
|--------|--------|------|
| 总时长上限 | 无 SIGALRM / signal.alarm | 进程跑多久都没人管 |
| 总条数上限 | `--max-forward-per-run` 默认 None | 444 条全发，50.3s/条 |
| 剩余时间预算 | 45s 固定 interval，无 elapsed check | 到时间不停，线性积压 |

浏览器 fallback 路径有 `consecutive_browser_errors >= 3 → break`（line 1895），但**不约束总条数/总时长**。

ZSXQ API 在 6-15 00:09 连续 3 次失败即降级 browser，整个 330min 走 browser fallback 路径（403/435 条），每条 50.3s（45s delay + 5s jitter + 发帖几秒）。

## 修复（2026-06-16 青龙执行）

### 四层防御

| 层 | 改动 | 文件 | commit |
|----|------|------|--------|
| L1 wrapper gtimeout | `gtimeout --kill-after=60 12600` 包裹 zsh 命令 | huben-forward-final.sh | 64382b7 |
| L2 Python SIGALRM | `signal.alarm(HARD_TIMEOUT)` + `raise SystemExit(124)` | forward_zsjx_to_huben.py | 4163150 |
| L3 Python soft timeout | 每条 record 前 `elapsed > SOFT_TIMEOUT → break` | forward_zsjx_to_huben.py | 4163150 |
| L4 拆批上限 | `--max-forward-per-run 200`（45s×200=9000s 安全预算）+ COUNT(*) 动态收缩 | run_forward_zsjx.sh | 5ed083e |

### 辅助改进

| 改动 | 文件 | commit |
|------|------|--------|
| T1-T4 单元测试（软超时/SIGALRM/正常路径/dry-run） | test_forward_huben_soft_timeout.py | df70a22 |
| 前置健康检查 lib（cookies/zsxq-cli/CDP/rate_state） | huben_health_check.sh | 65c8595 |
| regular.sh 防御性 gtimeout + early output | huben-forward-regular.sh | f869b76 |

### 超时参数

| 参数 | 值 | 含义 |
|------|----|------|
| FORWARD_SOFT_TIMEOUT | 9000s (2.5h) | 软超时：优雅停止，剩余记录 deferred |
| FORWARD_HARD_TIMEOUT | 12600s (3.5h) | 硬超时：SIGALRM 触发 SystemExit(124) |
| gtimeout | 12600s + kill-after=60s | 外层兜底：SIGALRM 失效时强杀 |
| max-forward-per-run | 200（默认）/ 25（regular） | 拆批上限 |

三道防线：soft timeout 先到 → 记录 deferred → 正常退出 rc=0；hard timeout 后到 → SIGALRM → exit 124；gtimeout 最后兜底。

## 反复模式归类

本次是 huben-forward 链路 5 天内第 5 次 incident（4 种形态），共享根因：**单点防护缺失 → 整链路脆弱**。

| 日期 | Incident | 缺失的防护 | 归类 |
|------|----------|-----------|------|
| 6-11 | routing dispatcher 派错 agentId | 派发门禁 | 路由 |
| 6-12 | exec fallback -lc 审批拦 | 审批门禁 | 执行 |
| 6-13 | cookie 6d 过期 | 凭证健康度门禁 | 凭证 |
| 6-13 | date-window buffer 漏数据 | 日期窗口门禁 | 数据 |
| **6-16** | **14400s 超时** | **资源/时长门禁** | **资源** |

建议立项：`HUBEN-FORWARD-DEFENSE-IN-DEPTH-2026-06`

## 防御深度建议

1. **短期（1 周）**：本次 P0+P1 已落地；6-17 09:00 regular 首次实战，6-17 23:00 final 第二次（最关键）
2. **中期（1 月）**：`huben_health_check.sh` 推广到所有 huben* cron；9 项 cookie/CDP/凭证门禁指标纳监控
3. **长期**：把"单点防护缺失"模式上升为 Hermes 层 lint/规则（类似 `check_hermes_layout.py`）

## 回滚

- `git revert <commit-sha>` 即可
- SIGALRM 误触发多 → HARD_TIMEOUT 调到 14400s 让 cron 自己杀
- gtimeout 缺 → `bash trap 'kill $pid' TERM` 手写

## 关键文件

- Python 主入口：`skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py` main() L2351-2426
- wrapper：`scripts/cron/no_agent/huben-forward-final.sh`
- 拆批脚本：`skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh`
- 健康检查：`scripts/cron/lib/huben_health_check.sh`
- 单元测试：`tests/test_forward_huben_soft_timeout.py`
