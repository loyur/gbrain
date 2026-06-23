# Orphan-Shim Import 失败诊断

`ModuleNotFoundError` + 顶层 stub 文件的识别与修复模式。

## 症状

cron 失败、错误是：

```
ModuleNotFoundError: No module named '<package>.<sub>.<module>'
```

发生在 import 阶段（不是业务逻辑阶段），所以**两个子命令都瞬间失败**、状态行全是 FAILED。

## 识别特征（四个一起出现即可判定）

1. 错误信息指向某个**内层**模块（如 `skills.rainevo.core.paths`），不是顶层三方包
2. `git log -- <inner_module_path>` 输出为空 → 该文件**从未被 git 跟踪**
3. 仓库内有**孤儿 stub 文件**（如顶层 `paths.py`），里面写：
   ```python
   from <package>.<sub>.<module> import A, B
   ```
4. 上下文能证明该内层模块是**有意识被删/被迁移**的（旁证）：
   - `ls <sub_dir>/` 没有该文件
   - 该子包的 `SKILL.md` 不再列出该模块
   - 该子包的 `__pycache__/` 没有该模块的 `.pyc`
   - 存在新版替代模块（迁移目标，名字不同）

## 真实案例（2026-06-23 rainevo-maintain cron）

| 项 | 值 |
|---|---|
| cron job_id | `e42b313e-4de9-4d19-b174-998ad474513b` |
| 失败信息 | `ModuleNotFoundError: No module named 'skills.rainevo.core.paths'` |
| 孤儿 stub | `~/.hermes/paths.py`（5 行） |
| 缺失模块 | `skills/rainevo/core/paths.py` |
| 替代模块 | `skills/rainevo/scripts/memory_consolidation/interface_paths.py` |
| 影响范围 | 9 个脚本仍 `from paths import`，但仅 cron 触发的 `fusion_write.py` 实跑 |

诊断命令串（可复用）：

```bash
# 1. 真实错误在哪一层日志
cat /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log | tail -20

# 2. 缺失模块是否真不在
ls -la /Users/loyuruan/.hermes/skills/rainevo/core/paths.py 2>/dev/null
cat /Users/loyuruan/.hermes/skills/rainevo/core/__init__.py
cat /Users/loyuruan/.hermes/skills/rainevo/core/SKILL.md  # 看官方文档列了哪些模块

# 3. 是否从未被 git 跟踪
cd /Users/loyuruan/.hermes && git log --all --oneline -- 'skills/rainevo/core/paths.py'
git log --all --oneline -- 'paths.py'

# 4. 找全部受影响的脚本
cd /Users/loyuruan/.hermes && grep -rn '^from paths import\|^import paths$' \
  --include='*.py' . 2>/dev/null \
  | grep -v venv | grep -v skills.backup | grep -v __pycache__

# 5. 是否有新版替代
find /Users/loyuruan/.hermes/skills -name 'interface_paths.py' -o -name '*_paths.py'
```

## 修复方案选择（最少 2 个候选，先评估再动手）

### A. 重建被删模块
让 `<sub>/paths.py` 重新导出 `WORKSPACE_ROOT`、`MEMORY_DIR` 等。
- 优点：9 个调用方脚本完全不动
- 缺点：动 SKILL.md 文档边界；如果 SKILL.md 已经迁移到新设计，会"复活"不该有的模块

### B. 把孤儿 stub 改成 self-contained 常量（本次选用）
把顶层 `paths.py` 从 stub 改成：
```python
"""paths.py — legacy compatibility shim.

<inner_module> 已迁至 <new_module>；本文件保留为老接口兼容层。
"""
from pathlib import Path

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes")
MEMORY_DIR = WORKSPACE_ROOT / "memory"

__all__ = ["WORKSPACE_ROOT", "MEMORY_DIR"]
```
- 优点：最小变更半径；不动 SKILL.md；不动 9 个调用方
- 缺点：硬编码路径写在 shim 里

### C. 全量迁移到新版模块
把所有 `from paths import` 改成 `from <new_module> import`。
- 优点：彻底干净
- 缺点：9 个文件改动；超出单点修复范围；应该单独立任务

**决策原则**：单点 cron 故障 → 选 B；如果是更大的清理任务 → 选 C 并派 L3/L4。

## 修复后的验证 checklist

```bash
# 1. import 链路通畅
cd /Users/loyuruan/.hermes && python3 -c "from paths import WORKSPACE_ROOT, MEMORY_DIR; print(WORKSPACE_ROOT, MEMORY_DIR)"

# 2. 触发失败的子命令单独跑通
python3 <offending_script>.py <sub_cmd> 2>&1 | tail -10

# 3. 完整 cron 脚本模拟
<cron_script_path>

# 4. 抽检 2-3 个兄弟脚本（不修它们，只确认 import 不报）
python3 -c "import importlib.util; [importlib.util.spec_from_file_location(m, '<path>/'+m+'.py') for m in ['memory_orchestrator', 'mem0_sync', 'diary_confluence']]"

# 5. review_gate 通过
scripts/review_gate.sh
```

## ⚠️ .gitignore 阻断 commit（常被忽视）

修复成功后 `git add <file>` 失败、信息是 "Use -f if you really want to add them"：

```bash
git check-ignore -v <file>    # 验证
cat .gitignore | grep -n '<file>'  # 看在哪一行被忽略
```

如果文件在 `.gitignore` 显式列表里（含 `paths.py` / `config.yaml` / `auth.json` 这类机器特定文件）：
- **不要 `git add -f`**：会绕过 gitignore 设计意图
- **不要从 .gitignore 删除该行**：会扩大变更范围
- **正确做法**：fix 落盘有效即可，**不 commit 也是对的选择**——本机配置不进入版本库

汇报格式：
- 状态：fix 落盘 / dry-run / cron 模拟 / review_gate 各项 PASS
- commit：因 .gitignore 阻断，保留 working tree
- 给主公 3 个走法选项（不 commit / 删 gitignore 行 / `git add -f`），附朱雀建议

## 与派工 Brief 的协同

派工 Brief 中要包含：
- 错误日志原文（至少 tail 20 行）
- 受影响脚本 grep 结果
- 已选修复方案（A/B/C）+ 一句话理由
- 验证 checklist（上述 5 步）
- "commit 如被 .gitignore 阻断不要硬 commit，保留 working tree 等裁决"——明确红线
- "不要重构其他 8 个脚本——超范围"
- "不要写'朱雀建议'——你是执行角色"