# Rainevo 目录树

> Last verified: 2026-06-14
>
> 目的：给 Rainevo 排查、派工、门禁和后续改造提供稳定入口。
> 本页只记录目录边界和放置规则，不替代各模块自己的 `SKILL.md` / `README.md`。

## 目录原则

- 一个功能面对应一个模块目录：`skills/rainevo/<module>/`。
- 新增 Rainevo 子能力时，优先落入现有模块；确需新增时只新增一个聚焦目录，不新增顶层 skill。
- 顶层 Python 文件只作为 skill、CLI、兼容或配置入口；业务逻辑应下沉到对应模块目录。
- 运行状态、报告、结晶输出不放入模块代码目录，分别进入 `state/rainevo/`、`reports/rainevo/`、`rainevo/`。
- 生成物和缓存目录不视为模块，例如 `__pycache__/`、`.DS_Store`。

## 主实现树

```text
skills/rainevo/
├── SKILL.md                         # Rainevo 总入口；定义边界、CLI、门禁和记忆约束。
├── tree.md                          # 本文件；维护一模块一目录的排查索引。
├── __init__.py                      # Python package 入口；不承载领域逻辑。
├── cli.py                           # 统一 CLI 入口；只做命令分发，领域逻辑归模块。
├── active_context.py                # 兼容入口；新增调用优先走 core/。
├── llm_config.py                    # 兼容入口；新增 LLM 配置优先走 core/。
├── requirements.txt                 # Rainevo 运行依赖清单。
│
├── core/                            # 共享基础模块：路径、上下文、LLM/config adapter、通用工具。
├── memory/                          # 持久记忆与 Wiki vault：raw -> compiled -> index 的主要数据面。
├── wiki_manager/                    # Wiki 编译、质量门禁、路径管理、健康检查和清理策略。
├── heal/                            # 保守自愈模块：cron/system/wiki 修复入口和守护脚本。
├── agent_ops/                       # 跨 Agent 运维接口：派工上下文、checklist、doctor、门禁契约。
├── gbrain/                          # 检索/索引引擎及其 upstream 工具链；保持为独立子项目边界。
├── cron/                            # Rainevo 相关定时任务脚本；权威调度仍以 ~/.hermes/cron/jobs.json 为准。
├── scripts/                         # 操作脚本集合；脚本应按职责继续下沉到子目录。
├── tests/                           # Rainevo 测试与回归用例。
├── references/                      # 长文档与设计记录：API、架构、迁移、命令、cron、ops。
├── wiki-content-management/         # Wiki 内容管理参考/兼容模块；编译执行面优先看 wiki_manager/。
└── .planning/                       # 临时方案与规划材料；不是运行模块。
```

## 外围目录

```text
~/.hermes/
├── rainevo/                         # 结晶/结论类 markdown 输出；不是代码模块目录。
├── state/rainevo/
│   ├── archive/                     # Rainevo 状态归档。
│   ├── manifests/                   # 实体、关系、生命周期等 manifest 输出。
│   └── trajectories/                # 演化/召回/治理轨迹。
└── reports/rainevo/                 # 审计、研究、升级计划等报告。
```

## 模块职责索引

| 模块目录 | 职责 | 优先查看 |
|---|---|---|
| `core/` | 跨模块共享能力，避免各模块重复实现路径、LLM、上下文逻辑。 | `core/SKILL.md` |
| `memory/` | 长期记忆、Wiki vault、raw/compiled/index 数据面。 | `memory/SKILL.md` |
| `wiki_manager/` | Wiki 编译、质量门禁、健康检查、路径迁移和清理。 | `wiki_manager/SKILL.md`, `wiki_manager/README.md` |
| `heal/` | cron/system/wiki 的保守自愈与 dry-run 检查。 | `heal/SKILL.md` |
| `agent_ops/` | Hermes 多角色派工接口、上下文种子、检查清单。 | `agent_ops/SKILL.md`, `agent_ops/references/` |
| `gbrain/` | 检索、索引、评测、远端同步等底层知识引擎。 | `gbrain/README.md` |
| `cron/` | Rainevo cron 脚本；调度定义不在此处。 | `cron/*.sh`, `~/.hermes/cron/jobs.json` |
| `scripts/` | 一次性或批处理脚本；复杂脚本应按主题建子目录。 | 具体脚本名 |
| `references/` | 架构、API、迁移、命令、例子、运维说明。 | 对应主题文档 |
| `wiki-content-management/` | Wiki 内容管理与 prompt 架构参考；避免把它当成新执行面。 | `wiki-content-management/SKILL.md` |

## 新增/排查规则

1. 新增功能先判断归属模块；能放入现有目录就不新建目录。
2. 新增模块必须有清晰职责边界，目录名使用小写蛇形或既有命名风格。
3. 新增模块至少提供一个稳定入口：`SKILL.md`、`README.md`、CLI 子命令或明确脚本。
4. 不把运行态文件放进模块根目录；JSONL、manifest、轨迹、报告进入对应外围目录。
5. 不在 `skills/` 下为 Rainevo 子域新增平级 skill；统一挂在 `skills/rainevo/` 下。
6. 修改 Wiki 编译、记忆、cron、权限、清理、删除、迁移前，先读对应模块说明和 Hermes 门禁规则。

## 已知例外

- `active_context.py`、`llm_config.py`：历史兼容入口；新代码优先依赖 `core/`。
- `wiki-content-management/`：保留为 Wiki 内容管理参考/兼容面；执行路径以 `wiki_manager/` 为准。
- `.planning/`：规划材料，不作为稳定模块边界。
- `memory/.smart-env/`、`memory/.state/`：记忆/索引运行态，由 `memory/` 承载，不外溢到模块根目录。
