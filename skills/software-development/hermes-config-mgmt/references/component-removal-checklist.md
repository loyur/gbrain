# 组件彻底删除/替换核查清单

> 当需要从系统中彻底删除或替换一个组件（如 skill、plugin、cron 任务）时，按此清单逐一清除所有引用点，避免残留导致配置错误或 cron 空跑。

## 核查维度

| # | 维度 | 检查命令 | 清理方式 |
|---|------|---------|---------|
| 1 | **安装目录** | `ls -la ~/.understand-anything/` | `rm -rf ~/<component>/` |
| 2 | **cron 任务** | `cronjob(action='list')` 搜组件名 | `cronjob(action='remove', job_id='<id>')` |
| 3 | **cron 脚本文件** | `ls ~/.hermes/scripts/cron/no_agent/<job-id>.sh` | `rm ~/.hermes/scripts/cron/<path>` |
| 4 | **disabled skill** | `ls ~/.hermes/skills/.disabled/<name>/` | `skill_manage(action='delete', name='...')` |
| 5 | **unified-upgrader registry** | `grep -rn '<name>' ~/.hermes/skills/unified-upgrader/` | 编辑 `registry.yaml` 删组件块 |
| 6 | **unified-upgrader high-risk-policy** | 同上 | 编辑 `high-risk-policy.yaml` 删对应段 |
| 7 | **SKILL.md 风险表** | `grep '<name>' ~/.hermes/skills/unified-upgrader/SKILL.md` | `patch` 移除行 |
| 8 | **跨 skill 引用** | `grep -rn '<name>' ~/.hermes/skills/` | 逐个 `patch` 移除 |
| 9 | **脚本集成** | `grep -rn '<name>' ~/.hermes/scripts/` | 移除检测逻辑 + 模板引用 |
| 10 | **测试 fixture** | `grep -rn '<name>' ~/.hermes/tests/` | 更新测试内容 |
| 11 | **state snapshot** | `find ~/.hermes -name '*<name>*' -path '*/snapshots/*'` | `rm` |
| 12 | **memory** | 检查 MEMORY.md / memory 条目 | 更新/移除 |
| 13 | **历史备份 (incidents/state-snapshots/)** | `grep -rn '<name>' ~/.hermes/incidents/ ~/.hermes/state-snapshots/ 2>/dev/null` | ⚠️ **不删** — 历史不可变日志 |

## 案例：Understand-Anything 替换为 codebase-memory-mcp

2026-06-25 实战，涉及 17 个变更点，详见 `skills/devops/codebase-memory-mcp/SKILL.md`。

## 验证确认

清理完成后：

```bash
# 1. 确认无残留引用
grep -r '<old-component-name>' ~/.hermes/skills/ ~/.hermes/scripts/ ~/.hermes/cron/ | grep -v 'incidents/\|state-snapshots/\|\.git/' | wc -l

# 2. 确认新组件注册到 config.yaml
grep -A 4 'mcp_servers:' ~/.hermes/config.yaml

# 3. 确认新组件二进制可用
which <new-bin> && <new-bin> --version

# 4. 确认 cron 列表中已无旧组件
cronjob action=list | grep -i '<old-component-name>' || echo "clean"
```
