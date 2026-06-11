# Cron 调度 — 运维文档

## 目录结构

```
cron/
├── jobs.json           # ✅ 版本化配置源（git 跟踪）
├── jobs-state.json     # ❌ 运行态状态（已 gitignore）
├── runs/               # ❌ 运行历史记录（已 gitignore）
├── logs/               # ❌ 运行日志（已 gitignore）
└── *.bak               # ❌ 备份文件（已 gitignore）
```

## 版本化边界

| 文件 | Git 状态 | 说明 |
|---|---|---|
| `jobs.json` | **跟踪并提交** | 唯一的配置定义源，所有 job 的 schedule、payload、delivery 均在此 |
| `jobs-state.json` | 忽略 | 运行态（下次触发时间、锁信息），由 gateway 自动管理 |
| `runs/` | 忽略 | 历史执行记录，纯运行产物 |
| `*.bak` | 忽略 | CLI 操作前的自动备份 |

## 变更方式与生效机制

| 变更途径 | 是否需要重启 | 说明 |
|---|---|---|
| CLI / API（`hermes cron`） | **无需重启** | gateway 热加载，立即生效 |
| 直接编辑 `jobs.json` 文件 | **需要 `hermes gateway restart`** | 文件变更不会自动被 gateway 感知 |

**推荐**：优先使用 CLI/API 操作，避免手动编辑文件后忘重启导致配置不一致。

## 常用操作

```bash
# 查看所有 job
hermes cron list

# 启用/禁用
hermes cron enable <job-id>
hermes cron disable <job-id>

# 手动触发
hermes cron trigger <job-id>

# 编辑后重启（仅限直接改文件时）
hermes gateway restart
```

## 恢复

如需回滚 `jobs.json`：

```bash
cd /Users/loyuruan/.hermes
git log --oneline -5 -- cron/jobs.json   # 查看历史
git checkout HEAD~1 -- cron/jobs.json     # 回退到上一版本
hermes gateway restart                    # 重启生效
```
