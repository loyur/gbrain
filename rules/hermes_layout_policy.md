# Hermes 目录结构与放置政策

> 生效日期：2026-06-11

## 目标

1. Hermes home 直接承载运行与治理资产，不再保留旧 agent 风格的顶层 `workspace/`。
2. Skill、脚本、模型、状态、日志、报告各归其位，避免兼容目录重新出现。
3. 迁移证据只放在 `migration/legacy-source/`，不得作为运行入口。

## 顶层目录

- `config.yaml`、`.env`、`auth.json`、`channel_directory.json` 等为 Hermes 入口配置。
- `cron/` 是 Hermes 定时任务权威目录，主配置为 `cron/jobs.json`。
- `skills/` 是 Hermes skill 的唯一活动入口。
- `plugins/` 只放符合 Hermes 插件规则的活动插件；旧 agent 插件清单不得直接放入这里启用。
- `scripts/` 放 Hermes 运维脚本和业务编排脚本。
- `models/` 放当前可被本地模型路由加载的模型资产。
- `venvs/` 放 Hermes 运行虚拟环境，例如 `venvs/hermes-runtime/`。
- `logs/`、`run/`、`state/`、`tmp/` 放运行态。
- `reports/`、`execution_receipt/` 放任务成果和审计证据。
- `memory/`、`memories/`、`skills/rainevo/memory/` 放运行记忆和 Rainevo 知识资产。
- `migration/legacy-source/` 仅保留迁移报告、回滚证据和不再作为运行入口的旧资产。

## 禁止项

- 顶层不得出现 `workspace/`，包括符号链接。
- 活跃配置、cron payload、脚本默认路径不得指向旧 workspace home 或旧 agent home。
- 旧 agent 插件 manifest 不得作为 Hermes 活动插件入口。
- 旧迁移备份不得散落在 `cron/`、`scripts/`、`reports/`、`archive/` 等活动目录中。
- 模型加载路径不得再使用 `workspace/model` 或 `workspace/models`。

## 迁移资产

- 已按 Hermes 规则落地的资产：
  - skills -> `skills/`
  - scripts -> `scripts/`
  - models -> `models/`
  - venv -> `venvs/hermes-runtime/`
  - state/logs/run/reports/data/db/templates/tests -> 顶层同名目录
- 未按 Hermes 插件规则适配的旧插件，只能保留在 `migration/legacy-source/` 等待人工重做。
- 历史报告、日志、memory 里的旧品牌字样可作为 provenance 保留，但不能被当前脚本或 cron 当作运行路径。

## 检查

变更结构后执行：

```bash
python3 scripts/check_hermes_layout.py --strict
```

该检查要求当前 Hermes home 符合 `config/hermes_layout_policy.json`，并会对顶层 `workspace/` 直接报错。
