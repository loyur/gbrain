# A2 修正版 — SHA 语义规范

## 背景

朱雀方案 A2 修正版（2026-06-15）重新定义了 no_agent wrapper 中 SHA
的使用语义，解决了 Pitfall 32/33 fixed-point 问题。

## 核心契约

| 位置 | 字段 | 含义 | 校验方式 |
|---|---|---|---|
| `jobs.json` → `payload.command_sha256` | 实际完整文件 SHA256 | wrapper `.sh` 文件的 `shasum -a 256` 结果 | B 段 hard check |
| wrapper L6 → `COMMAND_BODY_SHA256` | Legacy/command-body metadata | heredoc 命令体或历史 metadata，**不参与**完整性校验 | F 段仅记录，不 fail |

## 关键规则

1. `payload.command_sha256` **必须**等于 wrapper 实际文件 SHA（B 段 hard check，
   通过 `check_hermes_cron_consistency.sh` 强制执行）
2. `COMMAND_BODY_SHA256`（L6）是 legacy/command-body metadata，**不**与
   `payload.command_sha256` 比较（Pitfall 32/33 fixed-point 禁止）
3. 变量名改为 `COMMAND_BODY_SHA256` 以明确语义；旧名称 `COMMAND_SHA256`
   向后兼容但不再参与 F 段校验
4. 更改 wrapper 内容后必须重新计算实际 SHA 并更新 `jobs.json`

## 验证方法

```bash
# 验证 payload SHA = actual wrapper SHA
for w in <job-id>; do
  actual=$(shasum -a 256 scripts/cron/no_agent/$w.sh | awk '{print $1}')
  jobs_sha=$(python3 -c "import json; d=json.load(open('cron/jobs.json')); \
    [print(j['payload']['command_sha256']) for j in d['jobs'] if j['id']=='$w']")
  echo "$w: actual=$actual jobs=$jobs_sha"  # 期望一致
done
```

## 对应文件

- `scripts/check_hermes_cron_consistency.sh` — B 段 hard check + F 段 soft 记录
- `scripts/cron/no_agent/*.sh` — L6 `COMMAND_BODY_SHA256` 声明
- `cron/jobs.json` — `payload.command_sha256` 声明
