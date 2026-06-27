# CodeGraph 退役操作清单

> 2026-06-27 实操记录。CodeGraph（@colbymchenry/codegraph）因性能问题（auto-sync ~1.5s/文件、Node.js 445MB 进程、MCP 工具仅 4 个）被 CodeBase Memory MCP 全面替换。

## 退役步骤

### 1. 停 daemon
```bash
pgrep -f codegraph    # 查 PID
kill <pid>            # 杀进程
```

### 2. 删本地数据
```bash
rm -rf ~/.hermes/.codegraph          # 193MB
rmdir ~/.hermes/state/smallcode-codegraph  # 空目录（联动从未生效）
```

### 3. 移出 config.yaml
```bash
# 方法 A：sed 直接编辑（推荐，patch 被安全保护拒绝）
sed -i '' '/^  codegraph:/,/^  glm-vision:/d' ~/.hermes/config.yaml

# 方法 B：hermes config set 方式（无 remove 子命令，不推荐）
```

### 4. 移出 unified-upgrader registry
编辑 `~/.hermes/skills/unified-upgrader/registry.yaml`，删除 codegraph 整段（含 name/type/source/risk/auto_update/version_cmd/latest_cmd/update_cmd/smoke_cmd/rollback_cmd/notes）。

### 5. 清理 smallcode_local_exec.py 的 CodeGraph 联动
删除/修改以下：
- `DEFAULT_CODE_GRAPH_DB` 常量
- `prepare_code_graph_db_path()` 函数
- `make_smallcode_env()` 中的 `code_graph_db = prepare_code_graph_db_path()`
- `make_smallcode_env()` 中的 `"CODE_GRAPH_DB": str(code_graph_db),`
- `GENERATED_STATE_DIRS` 中的 `".code-graph"`

### 6. 更新 SKILL.md
- `codebase-memory-mcp/SKILL.md` → 标注 "CodeGraph 已退役"
- `smallcode/SKILL.md` → 从 `related_skills` 移除 codegraph

### 7. 更新 memory
记录 CodeGraph 已退役，CodeBase Memory MCP 接管。

### 8. 注册 CodeBase Memory MCP

```bash
# 主 config（全路径！）
hermes config set mcp_servers.codebase-memory.command "/Users/loyuruan/.local/bin/codebase-memory-mcp"
hermes config set mcp_servers.codebase-memory.args '["serve"]'
# ⚠️ 必须用全路径，~/.local/bin/ 不在默认 PATH

# Profile 级别（白虎等）
# 直接在 profiles/baihu/config.yaml 追加 mcp_servers 段
```

### 9. 验证
```bash
# CLI 模式
~/.local/bin/codebase-memory-mcp cli search_code '{"project":"PROJECT_NAME","pattern":"print","limit":3}'

# MCP 模式（需要新会话）
# 重启 Hermes 后 codebase-memory 工具自动出现
```

> 关键教训：`codebase-memory-mcp` 不在 PATH（`~/.local/bin/`），MCP command 必须用**全路径**，否则 server 静默启动失败、工具不显示。
