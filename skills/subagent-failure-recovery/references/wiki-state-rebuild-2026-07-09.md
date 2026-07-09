# Wiki State 重建 3× timeout → 独立脚本 + terminal 执行（2026-07-09）

> Case 5 of subagent-failure-recovery. Session-specific transcript for the batch-file-scan timeout pattern.

## 任务

Wiki 编译管线治理 Phase 1：将 `compiled_state_finance.json` 的 sources 从 183 条提升到 2000+ 条（目标覆盖率 80%+），修复 StateIndex 中 818 条指向废弃 MacClaw/ 旧路径的记录。

## 时间线

| 尝试 | 角色 | 载体 | API call | 耗时 | 结果 |
|------|------|------|----------|------|------|
| 1 | 白虎 | delegate_task | 36 | 600s | timeout，无产出 |
| 2 | 青龙 | delegate_task | 34 | 600s | timeout，探索超时 |
| 3 | 朱雀 | delegate_task | 27 | 600s | timeout，写脚本超时 |
| **4** | **大象** | **write_file + terminal** | **2** | **24s** | **✅ 705 state entries** |

## 子代理失败模式

三次 timeout 的 API call 分布高度一致：
1. 先读 `compiler.py`（3-5 次 read_file + search_code）
2. 再读 state JSON 备份和 StateIndex（2-3 次 read_file）
3. 开始扫描 compiled 文件：`MACWIKI/rglob("*.md")` + 逐个 `read_file`
4. 还没跑到 `write_file` 就 600s 超时

**关键发现**：子代理在扫描到约 500-800 个文件时超时（34-36 次 API call），完全没机会执行修复逻辑。这不是"任务太难"，而是"API call 数量超出了设计容量"。

## 终局执行

大象写 `/tmp/rebuild_state.py`（13KB，单文件） + `terminal("python3 /tmp/rebuild_state.py", timeout=300)`：

1. `write_file` 一次：写入 430 行 Python（扫描、解析、映射、哈希、写入）
2. `terminal` 一次：24 秒跑完，输出 705 state entries
3. 随后一次验证：`python3 -c` 检查覆盖率

## 检测信号（供下次快速识别）

如果 `delegate_task` 返回的 API call 清单中：
- `read_file` ≥ 20 次
- `write_file` + `patch` + `cronjob` 合计 ≤ 2 次
- `terminal` 中出现 `cat`/`head`/`ls`/`find`/`wc` 但无 `python3` 脚本执行
- duration 正好 600s（被 child_timeout 截断）

→ 强烈怀疑是"批量文件扫描 timeout"，立即切换到独立脚本模式。
