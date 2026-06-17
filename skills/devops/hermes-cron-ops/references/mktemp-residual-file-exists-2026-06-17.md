# mktemp 残留 → File exists 诊断 Recipe (2026-06-17)

## 指纹 (fingerprint)

cron 任务失败时同时满足以下全部条件，可判定为 mktemp 残留撞 File exists：

1. `cron output/<job_id>/<date>.md` 显示 `Status: script failed` + `Script exited with code -9`
2. `~/.hermes/logs/cron/no_agent/<job_id>_<stamp>.log` **0 字节**
3. 残留文件存在：
   ```bash
   ls -la /var/folders/*/T/hermes-cron-<job_id>.XXXXXX.sh
   # 文件名是字面 XXXXXX（X 没被随机替换），size = 0 或 ~293 字节
   ```

如果第 3 条不成立，`exit -9` 几乎肯定是真 OOM/SIGKILL（去查 macOS log show `jetsam` / `killed`）。

## 根因

macOS BSD `/usr/bin/mktemp` 对模板 `template.XXXXXX.suffix` **不替换 X**（实测，非文档行为）：

```bash
# 末尾有后缀 .sh → 不替换
/usr/bin/mktemp -u "${TMPDIR:-/tmp}/test.XXXXXX.sh"
# 返回: /var/folders/.../T//test.XXXXXX.sh  (X 字面)

# 无后缀 → 正常替换
/usr/bin/mktemp -u "${TMPDIR:-/tmp}/test.XXXXXX"
# 返回: /var/folders/.../T//test.FrfNUz  (随机串)
```

后果：所有用 `XXXXXX.sh` 模板的 wrapper（~30 个 `~/.hermes/scripts/cron/no_agent/*.sh`）每次跑都用**字面同名**临时文件 → 上一轮 SIGKILL/异常退出后 trap 没清掉（mktemp 失败时 `cmd_file=""`，`rm -f ""` 不删东西）→ 下一轮 `mkstemp failed: File exists`。

只有 `huben-forward-regular.sh` 是已修好的（X 在末尾 + 无 `.sh` 后缀）。

## 应急流程（5 步恢复）

```bash
# 1. 找所有 hermes-cron 残留文件
find /var/folders -name "hermes-cron-*" -type f 2>/dev/null

# 2. 清掉（注意只看带 .sh 字面后缀的，没替换 X 的）
ls -la /var/folders/*/T/hermes-cron-<job_id>.XXXXXX.sh 2>/dev/null
rm -f /var/folders/*/T/hermes-cron-<job_id>.XXXXXX.sh

# 3. 补跑（cronjob run 是 fire-and-forget，5-9 分钟）
#    走 hermes 自带工具，不要直接 bash 跑 wrapper
cronjob action=run job_id=<job_id>

# 4. 等几分钟后核验 output（silent = 成功，failed = 仍失败）
sleep 240 && cat $(ls -t ~/.hermes/cron/output/<job_id>/*.md | head -1)

# 5. 验证 mktemp 临时文件已被 trap 清理
ls -la /var/folders/*/T/hermes-cron-<job_id>* 2>/dev/null
# 期望：无残留
```

## 实际案例：2026-06-17 05:20 cron "Wiki 增量路由编译窗口"

| 步骤 | 结果 |
|---|---|
| 失败首查 | `2026-06-17_05-23-54.md` `Status: script failed, exit -9` |
| run_log | 0 字节（wrapper 失败在 echo 之前） |
| 残留 | `/var/folders/.../T/hermes-cron-821e3498-...XXXXXX.sh` size=293 mtime 05:20 |
| mktemp 验证 | `mkstemp failed on ...XXXXXX.sh: File exists` rc=1 |
| 物理内存 | 64GB 空闲 1GB → **不是 OOM**，macOS log show 无 jetsam |
| 清残留后补跑 | 5 分钟 silent 成功，`HERMES_CRON_OK wiki-compile-medium-0520`，trap 正常清理 |

## 关键诊断命令集合

```bash
# 1. 找所有未修 wrapper（X 不在末尾的）
grep -lE 'mktemp.*\.XXXXXX\.[a-z]+' ~/.hermes/scripts/cron/no_agent/*.sh

# 2. 找所有 mktemp 残留（不管哪个 job）
find /var/folders -name "hermes-cron-*" -type f 2>/dev/null

# 3. 跑成功后是否清掉（trap 是否生效）
ls -la /var/folders/*/T/hermes-cron-<job_id>* 2>/dev/null

# 4. 当下崩溃原因（OOM vs 其他）
log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h --style compact
# 期望输出非空 = 真 OOM；空 = 不是 OOM

# 5. 跑补跑
cronjob action=run job_id=<job_id>
```

## 根治方案（**不是大象的活，要立项**）

主公偏好：incident → 立项 → 朱雀出方案 → 青龙执行。

**触发条件**：mktemp File exists 命中 ≥1 次 + 看到 `grep -lE 'mktemp.*\.XXXXXX\.[a-z]+' ~/.hermes/scripts/cron/no_agent/*.sh` 有非 huben-forward-regular 的命中。

**Brief 关键内容**：
- 现象：~30 个 wrapper 模板 `template.XXXXXX.sh` 在 macOS BSD mktemp 下不替换 X，每次撞残留
- 修复模式：批量改 `XXXXXX.sh` → `XXXXXX`（X 放末尾 + 去 `.sh` 后缀）
- 验证：每个 wrapper 改完跑 `mktemp -u` 看返回随机串而非字面 X
- 边界：保留 `cmd_file=$(mktemp ...)` 写法（trap cleanup 仍工作），不重写 wrapper 结构
- 测试：清残留 + cronjob run 验证 silent 成功 + trap 自动清理

**不要大象自己改 wrapper**（hermes-cron-ops 边界："不做代码修复，那是青龙/朱雀的事"）。大象只做诊断 + 应急补跑 + 立项触发。
