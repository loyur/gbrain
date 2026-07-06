# GLM 模型迁移检查清单

> 在 `zai` provider 上切换 GLM 模型版本（如 glm-4.7 → glm-5-turbo）的重复性操作指南。
> 适用场景：模型版本升级、provider 端点迁移、API 淘汰。

## 一、迁移范围速查表

| # | 文件类型 | 路径 | 典型改动 |
|---|----------|------|---------|
| 1 | **核心常量** | `skills/rainevo/core/llm_config.py` | `_DEFAULT_MODEL` |
| 2 | **Skill shim** | `skills/xunfei/runtime.py`, `cli.py`, `__init__.py`, `SKILL.md` | `DEFAULT_MODEL`、`alias`、docstring |
| 3 | **管道脚本** | `scripts/wiki_compile_window.py`, `wiki_compile_router.py` | `model_chain` |
| 4 | **编译模块** | `skills/rainevo/wiki_manager/daily_info_compile.py` | 三档路由、final reduce、audit fallback |
| 5 | **爬虫后处理** | `scripts/postcrawl_refine.py` | healthcheck probe、easy/medium provider model |
| 6 | **预处理** | `scripts/daily_info_preprocess.py` | triage 注释 |
| 7 | **路由代理** | ~~`scripts/glm_router_proxy.py`~~（2026-07-05 移除，zai 直连 coding plan 端点） | 已删除，不再需要 |
| 8 | **Cron 环境变量** | `scripts/cron/no_agent/crawl-*.sh` ×5 | `SF_CRAWLER_PREPROCESS_REMOTE_MODEL` |
| 9 | **工具脚本** | `scripts/zhipu_vl.py` | 默认 `GLM_VL_MODEL` |
| 10 | **批量重编** | `skills/rainevo/scripts/batch_recompile_v3_daemon.py`, ~~`batch_recompile_v3.sh`~~（2026-07-06 删除，过时 venv 路径，功能由 `.py` 版 + CLI `compile batch-daemon` 覆盖） | docstring/comment |
| 11 | **测试断言** | `skills/rainevo/wiki_manager/tests/test_daily_info_template.py` | model label、assertion 值 |
| 12 | **模型名常量** | `_DEFAULT_MODEL` **保留不变**（向后兼容） | 只改值，不改名 |

## 二、搜索命令

```bash
# 1. 运行时脚本（必须改）
grep -rn 'zai/glm-4\.7\|glm-4\.7' scripts/ --include='*.py' --include='*.sh'

# 2. 核心库
grep -rn 'zai/glm-4\.7\|glm-4\.7' skills/rainevo/core/llm_config.py

# 3. xunfei shim
grep -rn 'glm-4\.7' skills/xunfei/

# 4. wiki_manager
grep -rn 'glm-4\.7' skills/rainevo/wiki_manager/

# 5. cron 环境变量
grep -rn 'REMOTE_MODEL=glm-4\.7' scripts/cron/no_agent/
```

## 三、修改模式

### 3.1 完整模型名（含 provider）

| 旧 | 新 |
|---|---|
| `zai/glm-4.7` | `zai/glm-5-turbo` |
| `"zai/glm-4.7"` (Python 字符串) | `"zai/glm-5-turbo"` |

### 3.2 裸模型名

| 旧 | 新 |
|---|---|
| `"glm-4.7"` | `"glm-5-turbo"` |
| `DEFAULT_MODEL = "glm-4.7"` | `DEFAULT_MODEL = "glm-5-turbo"` |
| `model="glm-4.7"` | `model="glm-5-turbo"` |

### 3.3 文档/注释

| 旧 | 新 |
|---|---|
| `glm-4.7（中等难度）` | `glm-5-turbo（中等难度）` |
| `medium→glm-4.7` | `medium→glm-5-turbo` |
| `default_chain(glm-4.7→deepseek)` | `default_chain(glm-5-turbo→deepseek)` |

### 3.4 环境变量（crawl 脚本）

```
SF_CRAWLER_PREPROCESS_REMOTE_MODEL=glm-4.7  →  SF_CRAWLER_PREPROCESS_REMOTE_MODEL=glm-5-turbo
```

## 四、不需要改的

| 项目 | 理由 |
|------|------|
| 变量名 `_DEFAULT_MODEL` | 只是常量名，值已更新。除非下次迁移新模型名完全不同才需重命名 |
| 模型映射 `"glm-4.7": "GLM-5.2"` (glm_router_proxy.py:51) | 逆向兼容——旧调用方仍可能发 `glm-4.7` |
| 历史文档/参考资料中的 `glm-4.7` | 真实历史记录，保留不产生运行时影响 |
| profile `config.yaml` 的 `model.default` | 因为 `_DEFAULT_MODEL` 已被大模型路由链引用，profile 的 `model.default` 是 zai provider 的冗余字段，不改不影响路由 |

## 五、验证步骤

### 5.1 运行时回归

```bash
# 确认所有运行时脚本已更新
grep -rn 'zai/glm-4\.7\|glm-4\.7' scripts/ --include='*.py' --include='*.sh' \
  | grep -v '历史引用\|glm-5\.2.*glm-4\.7' \
  || echo "✅ 无运行时残留"

# 确认 core llm_config
grep -n 'glm-4\.7' skills/rainevo/core/llm_config.py || echo "✅ llm_config 已清"

# 确认 daily_info_compile
grep -n 'glm-4\.7' skills/rainevo/wiki_manager/daily_info_compile.py || echo "✅ daily_info_compile 已清"
```

### 5.2 管道验证

```bash
# 检查模型路由正确性
python3 -c "
from skills.rainevo.core.llm_config import _DEFAULT_MODEL
assert 'glm-5-turbo' in _DEFAULT_MODEL, f'Unexpected default: {_DEFAULT_MODEL}'
print('✅ Core config points to glm-5-turbo')
"
```

### 5.3 集成验证（可选）

```bash
# 触发一次 real API call 确认连通性
hermes --profile xuanwu chat -q "回复OK两字" --yolo
```

## 六、历史迁移记录

| 日期 | 来源 | 去向 | 负责人 |
|------|------|------|--------|
| 2026-06-28 | 讯飞 `astron-code-latest` | `glm-4.7` (zai) | 主公指令 |
| 2026-07-04 | `glm-4.7` (zai) | `glm-5-turbo` (zai) | 主公指令 |
