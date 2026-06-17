# Huben-Forward-Final 断连崩溃诊断 + 孤儿恢复（2026-06-17）

## 故障现场

- 任务：`huben-forward-final`（`0 23 * * *`，`FORWARD_DRAIN_ALL=1`）
- 退出：`exit_code=1`，duration 4877s
- 末端异常：

  ```
  psycopg.OperationalError: consuming input failed: server closed the connection unexpectedly
  	This probably means the server terminated abnormally
  	before or while processing the request.
  ```

  栈顶在 `mark_zsxq_forwarded()` → `cur.execute()`。

## 根因

`forward_zsjx_to_huben.py` 在 `forward_zsxq()` 入口用一次性长连接：

```python
with psycopg.connect(get_db_url()) as conn:
    for idx, rec in enumerate(records, start=1):
        ...
        mark_zsxq_forwarded(conn, ...)   # 第 31 次 commit 时断连
        conn.commit()
```

- 24+ 分钟跨 30+ 条 commit
- Supabase / PgBouncer 端 idle timeout 断开连接
- psycopg 检测到服务端关闭 → 抛 `OperationalError`
- 整进程未被捕获 → 顶层 `raise SystemExit(main())` 直接 exit 1

## 已发未 mark 孤儿（关键风险）

- db_id=118616 已成功发到虎贲（topic_id=22255245281181841，group=短评&信息）
- 但 `mark_zsxq_forwarded` 失败 → DB 里 `forwarded_to_huben` 仍 false
- **下次 7:00 `huben-forward-regular` 会**重发**这条到虎贲**（脚本幂等查只在 ZSXQ API 报"内部错误"时触发，普通成功路径不查）
- 手动 mark 防御：

  ```python
  import sys; sys.path.insert(0, "/Users/loyuruan/.hermes")
  from skills.SupremeFormless.core.settings import get_db_url
  import psycopg

  with psycopg.connect(get_db_url()) as conn, conn.cursor() as cur:
      cur.execute("""
          UPDATE news_data
             SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                 || jsonb_build_object(
                     'forwarded_to_huben', true,
                     'forwarded_to_huben_at', to_char(NOW() AT TIME ZONE 'Asia/Shanghai',
                                                      'YYYY-MM-DD"T"HH24:MI:SS"+"08:00'),
                     'forwarded_to_huben_topic_id', %s::text,
                     'forwarded_to_huben_target_group_id', %s::text,
                     'forward_mark_recovered_by', 'manual_recovery_after_pg_disconnect_<date>'
                   ),
                 updated_at = NOW()
           WHERE id = %s
      """, ("<topic_id>", "48884148284128", <db_id>))
      conn.commit()
  ```

- `forward_mark_recovered_by` 标记字段用于审计追溯"这是被手动补 mark 的，不是脚本正常 mark 的"

## 修复（commit bd5a0c3c，L2 中等）

青龙派工结果：
- 新增 helper `_mark_forwarded_with_reconnect`（2144 行）
  - 捕获 `psycopg.OperationalError / psycopg.InterfaceError`
  - 断连时 `conn.close()` 静默吞错 → 新建 `psycopg.connect(get_db_url())` 短连接执行 mark + commit
  - 不替换调用方持有的原 conn（避免外部状态污染）
- 替换 2 处调用点：
  - `publish_zsxq_record_api` 末尾（1555 行）
  - `_publish_zsxq_api_with_retry` 幂等命中分支（1614 行）
- main() 顶层 OperationalError 兜底（2520 行）：
  - 整段 `forward_zsxq(args)` 包 try/except
  - 捕获后 `summary["zsxq"] = {"status": "partial_failure", "error": "db_connection_closed", ...}`
  - 让 cron rc=0（因 partial_failure 已在 exit code 判断中映射为 0）

**与 brief 的一个适配**：brief 给的 helper 代码默认 psycopg 已全局 import，但 `forward_zsjx_to_huben.py` 里 `import psycopg` 是**各函数内部局部**（1686/2017/2068/2186/2207 行），不是全局。helper 和 main() 兜底各加了一行 `import psycopg`。**下次写 SF skill 脚本派工 brief 时要注意这点**。

## 通用诊断流程（适用任何多步副作用 cron）

1. **抓异常位置** — `tail -30 logs/cron/no_agent/<job_id>_<timestamp>.log`，找 traceback 最末行
2. **判别是 DB 异常还是外部 API 异常** — `psycopg.*` / `DatabaseError` → DB 侧；`HTTPError` / `urllib.error.*` → 外部
3. **检查是否产生"已发未 mark"孤儿**：
   - 读 forward log：`grep -E "ZSXQ API 转发成功 db_id=.*topic_id=" | tail -5`
   - 读 DB：`SELECT id, extended_fields->>'forwarded_to_huben' FROM news_data WHERE id IN (...)`
   - 不一致的就是孤儿
4. **手动 mark 孤儿**（用上面的 SQL 模板，标记 `forward_mark_recovered_by`）
5. **派青龙修根因**（不是降级为 warning，是补断连重连 + 顶层兜底）
6. **fresh verification 2 件套**（角色汇报 + path 抽查）+ Rainevo crystallize

## 历史孤儿提醒

db_id=118607 也是未 mark 孤儿（更早就失败遗留），下次 regular 会重发。如要清理用同 SQL 模板。
