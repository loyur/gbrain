# Cron-Heal-Watcher 操作模式

> 辅助 cron-heal-watcher 的白虎自愈闭环诊断。作为 `hermes-multi-role-system` 的操作参考，不单独使用。

## 证据采集链

```bash
# 1. 整体状态 — jobs.json
cat ~/.hermes/cron/jobs.json | python3 -c "
import sys,json
j=json.load(sys.stdin)
for job in j['jobs']:
    e = job.get('last_error') or job.get('last_delivery_error')
    if e or job.get('last_status')=='error' or job.get('last_delivery_error'):
        print(f\"{job['name']:30s} [{job.get('last_status','?'):10s}] {str(e)[:80]}\")
"

# 2. 最近 output 文件
ls -lt ~/.hermes/cron/output/<job-id>/ | head -3

# 3. Baihu 是否已提交修复
cd ~/.hermes && git log --oneline --grep="fix(self-heal)" -5
cd ~/.hermes && git log --oneline --grep="baihu\|self-heal" -5
```

## 失败模式分类

### A. Broken pipe（cron-heal-watcher 自身）

**现象**：两次连续 `RuntimeError: [Errno 32] Broken pipe`，output 文件仅 ~4.4KB（仅 Prompt + Error 段，无实质报告）。

**根因**：LLM provider 端瞬态断连（上游关闭连接后下游仍在写入）。Agent 的完整 Prompt (~4.4KB) 被写入 output，但 LLM 产生 Response 时连接已断。

**处置规则**：
| 连续失败次数 | 操作 |
|---|---|
| 1-2 次 | 不派工。标记瞬态，下轮自验。 |
| 3+ 次 | 派白虎排查 provider/网络/pipe buffer。 |

**历史案例**：2026-06-14 12:22 和 18:09 两次连续 Broken pipe 后，18:09 的下轮（00:00+）自动恢复。未派工。

### B. 编码解码失败（Tushare GBK）

**现象**：`'utf-8' codec can't decode byte 0xbc...` — no_agent 脚本输出含 GBK 字节，cron supervisor UTF-8 解码失败。

**症状**：job 标记为 error，但脚本本身很可能成功执行完（有 stdout 但被 cron 截获时报错）。

**已知修复**：
1. 删除 `export PYTHONIOENCODING=gbk:replace`
2. 删除 `iconv -f gbk -t utf-8//replace` 管道
3. 直接 `>"$run_log" 2>&1`，不使用编码转换
4. 对齐同类正常工作脚本的风格

**案例**：tushare-ths-member-weekly (commit `8003225`)

### C. 投递限流（微信/飞书）

**现象**：`Weixin send failed: iLink sendmessage rate limited; cooldown active for 30.0s` 或飞书类似限流。

**处置**：脚本执行本身成功（`last_status: "ok"`），仅通知投递被限流。无需修复，下次自动重试。限流通常在短暂冷却后自行恢复。

## 自愈闭环验证

自愈 = 检测 → 派白虎 → 白虎修复 → review gate + commit → 下次巡检核验

### 白虎修复确认方法

```bash
# 确认修复是否已落地
cd ~/.hermes
git log --oneline --grep="fix(self-heal)" -5
# 查具体改动
git show <commit> --stat
# 确认 review gate 通过（commit 存在 ≈ gate 通过）
```

### 待验证修复标志

| 状态 | 含义 | 下一步 |
|---|---|---|
| commit 存在 | 白虎已完成修复 + gate 通过 | 等待下一次调度验证 |
| commit 不存在但已派工 | 白虎本次可能尚未完成 | 下轮巡检重试 |
| 3+ 次巡检未修复 | 白虎派工可能失败 | 重派 + 明确时间和证据 |
