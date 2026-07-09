# State Coverage Debug Methodology

> 2026-07-08 实战确立。当怀疑增量编译管线停摆（compiled 有新文件但增量编译永不触发）时，按本流程诊断。

## 三层逐级排查

编译器的增量编译判定路径：**State content_hash → mtime fallback → StateIndex fallback**。任一层失效都可能造成停摆。

### Layer 1: Content Hash 匹配（最优先）

```python
# 文件: compiler.py → _source_needs_compile()
# 1. 查 state 中是否有该 raw 的记录（_raw_state_key 计算 key）
# 2. 有 → 比较 content_hash → 不变则 skip
# 3. 无 → 进入 Layer 2

# 验证：
MACRAW=~/.hermes/skills/rainevo/memory/macraw
MACWIKI=~/.hermes/skills/rainevo/memory/macwiki
state_dir=$MACWIKI/../.state  # = skills/rainevo/memory/.state

python3 -c "
import json, pathlib
state_file = pathlib.Path('$state_dir/compiled_state_finance.json')
if state_file.exists():
    d = json.loads(state_file.read_text())
    src = d.get('sources', {})
    print(f'State sources count: {len(src)}')

raw_dir = pathlib.Path('$MACRAW/finance/raw')
raws = list(raw_dir.rglob('*.md'))
print(f'Raw files: {len(raws)}')

# 检查 key 格式是否匹配
if state_file.exists():
    key_set = set(src.keys())
    match = sum(1 for r in raws if str(r.relative_to(raw_dir.parent.parent)) in key_set)
    print(f'Key-match rate: {match}/{len(raws)} = {match/len(raws)*100:.1f}%')
"
```

**Key insight**: 如果 state 记录的 key 格式与 `_raw_state_key()` 计算的不一致，state 查找永远 miss。格式化输出 state 里存储的 key 与 `_raw_state_key(raw_path)` 的输出对比即可发现。

### Layer 2: mtime Fallback

```python
# state 记录不存在时，_source_needs_compile 降级到 mtime 比较：
#    src_mtime <= tgt_mtime → return False (skip)
# 
# 关键条件：_candidate_compiled_paths() 必须在 compiled 目录中找到
# 与 raw 文件命名模式匹配的 compiled 文件。

# 验证：取一个无 state 记录的 raw，检查是否有匹配的 compiled
python3 -c "
import json, pathlib, datetime
state_file = pathlib.Path('$state_dir/compiled_state_finance.json')
state = json.loads(state_file.read_text()) if state_file.exists() else {'sources': {}}
sources = state['sources']

raw_dir = pathlib.Path('$MACRAW/finance/raw')
macwiki = pathlib.Path('$MACWIKI')

not_in_state = [r for r in raw_dir.rglob('*.md') 
                if str(r.relative_to(raw_dir.parent.parent)) not in sources]

# 对无 state 的 raw，检查 compiled 文件名模式是否匹配
# raw 文件名: wechat-inbound-xxx.md, zsxq-local-xxx.md
# compiled 文件名: 概念名.md, 000001.SZ-平安银行.md
# 通常文件名完全不匹配！
for r in not_in_state[:5]:
    fn = r.stem
    found = False
    for compiled_root in (macwiki / 'finance').iterdir():
        if not compiled_root.is_dir(): continue
        targets = list(compiled_root.glob(f'{fn}.md')) + \
                  [t for t in compiled_root.rglob(f'{fn}.md')]
        if targets:
            found = True
            break
    print(f'{r.name}: compiled_found={found}')
print(f'No-state raw files: {len(not_in_state)}')
"
```

**Key insight**: 如果 raw 文件名（爬虫写入的长随机名）与 compiled 文件名（规范化概念名/代码名）完全不匹配，mtime fallback 也无法找到目标 → 理论上应触发编译。但如果同时 `_candidate_compiled_paths()` 也不返回有效目标，则编译不会触发。

### Layer 3: StateIndex 路径

```python
# _source_needs_compile() 的 mtime 分支依赖 StateIndex
# StateIndex 从 ~/.hermes/state/index_memory_content_hashes.json 读取
# 需要检查该 file 的路径是否指向当前 vault 布局

# 验证：
python3 -c "
import json, pathlib
idx_file = pathlib.Path('$HOME/.hermes/state/index_memory_content_hashes.json')
if idx_file.exists():
    idx = json.loads(idx_file.read_text())
    print(f'StateIndex entries: {len(idx)}')
    for k in list(idx.keys())[:3]:
        print(f'  {k}')

# 检查是否指向旧路径（如 MacClaw）而非当前路径（macwiki/macraw）
legacy = [k for k in idx if 'MacClaw' in k or 'macclaw' in k]
print(f'Legacy-path entries: {len(legacy)}/{len(idx)} ({len(legacy)/len(idx)*100:.1f}%)')
" if idx_file.exists()
```

**Key insight**: 如果 StateIndex 中的路径指向旧 vault 布局（如 `MacClaw/`），而实际文件在 `macraw/` 下，mtime fallback 将找不到任何 compiled 文件。

## 跨 profile state 文件确认

同一机器有多个 state 副本，只有 `WIKI_ROOT.parent / '.state'` 是编译管线实际使用的活跃副本。其他副本可能：

| 位置 | 用途 | 是否活跃 |
|------|------|---------|
| `skills/rainevo/memory/.state/` | `WIKI_ROOT.parent / '.state'` — 编译器实际读取 | ✅ 活跃 |
| `~/.hermes/memory/.state/` | 旧框架 state，有时也含数据 | ❌ 框架未用 |
| `profiles/*/skills/rainevo/memory/.state/` | 各 profile 副本 | ❌ 对应 profile 只在 profile 下运行编译器时用 |
| `migration/legacy-source/...` | 迁移前备份 | ❌ 存档 |

活跃 state 由 `_compiled_state_path()` 决定：
```python
state_dir = WIKI_ROOT.parent / ".state"
# WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki"
# = ~/.hermes/skills/rainevo/memory/macwiki
# state_dir = ~/.hermes/skills/rainevo/memory/.state
```

## 故障模式速查

| 现象 | 可能根因 | 验证方法 |
|------|---------|---------|
| state sources 数远小于 raw 文件数 | state 从未全量重建过 | Layer 1 验证 |
| state 记录的 key 格式与 `_raw_state_key()` 输出不一致 | state 记录函数与读取函数使用不同路径归一化 | 打印 key 值对比 |
| mtime 分支找不到 compiled 文件 | raw 文件名与 compiled 文件名完全不匹配（爬虫随机名 → 规范化概念名） | Layer 2 验证 |
| StateIndex 全部指向 MacClaw | 未在 vault 迁移后重建 StateIndex | Layer 3 验证 |
| 全部三层都无法匹配 → 新 raw 也无法触发编译 | `_candidate_compiled_paths()` 自身有 bug | 手动追踪单个 raw 的全路径 |
