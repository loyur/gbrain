# no_agent 脚本故障排查参考

## 通用诊断流程

1. **确认故障**: `cronjob action=list` 查 last_status 和 last_run_at
2. **读脚本**: 查看 `scripts/cron/no_agent/<job_id>.sh`——理解实际执行的命令和环境变量
3. **查运行日志**: `logs/cron/no_agent/<job_id>_<timestamp>.log`（脚本自己的 stdout/stderr）
4. **查业务日志**: 脚本中指向的专门日志（如 `logs/system_crontab/` 下的专属 log）
5. **查系统依赖**:
   - LLM 服务: `ps aux | grep ollama` / `ps aux | grep llama-server`
   - API 可用: 直接 curl 测试端点
   - 资源: cron_guard 日志（mem_preflight 是否跳过）
6. **直接执行命令**（用脚本中相同的环境变量）复现问题，减少 `--limit` 缩小验证量级
7. **读源码**确认 API 响应解析逻辑——特别关注模型返回字段的预期（`content` vs `reasoning`）

## 常见失败模式

### 6. gbrain list 输出列映射错误

**症状**: 脚本显示 `最近写入: hermes-session`（应该是日期，却显示了类型名）。
**原因**: `gbrain list --type hermes-session` 的输出格式是制表符分隔的四列：`slug<TAB>type<TAB>date<TAB>title`。日期在第 **3** 列（`$3`），不在第 2 列。
**修复**: `awk 'NR>1{print $3}'` 而非 `$2`。
**验证**:
```bash
bash skills/rainevo/scripts/gbrain_exec.sh list --type hermes-session 2>/dev/null | head -3
# ai/raw/hermes-session/2026-06-24/xxx hermes-session 2026-06-24 Turn 1
# 列:    $1 (slug)        $2 (type)  $3 (date) $4 (title)
```

### 1. qwen27b/Qwen3 思考模式导致 content 为空

**症状**: 日志连续出现 `reason=non_json elapsed=44-93s output=''`
**原因**: Qwen3 模型的 thinking mode：模型先输出 `reasoning` 字段（思维链），`content` 在思考完成前为空。如果 `max_tokens` 或请求 timeout 在思考完成前触发，`content` 始终为空。
**验证**:
```
curl http://127.0.0.1:11434/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen27b","messages":[{"role":"user","content":"test"}],"stream":false}'
```
响应中 `choices[0].message.content` 为空，`reasoning` 有内容 → 确认 issues。
**修复**:
- 切换后端: 设置 `SF_CRAWLER_PREPROCESS_BACKEND=xunfei`（讯飞 Astron Code，已验证稳定）
- 或增大 timeout 等思考完成（不推荐——Qwen3 思考时间不可控）
- 或创建非 thinking Modelfile（`SYSTEM /no_think` 不一定生效，需验证）

### 2. Ollama 服务未启动

**症状**: `reason=request elapsed=0.01s output='<urlopen error [Errno 61] Connection refused>'`
**原因**: cron 启动时 Ollama 还没加载完成（首次加载 ~2-5min）
**修复**:
- 调整 cron 调度时间避开重启时段
- 或用 cron_guard 确保服务就绪
- 或启用 warmup 机制

### 3. cron 脚本运行超时被截停

**症状**: 日志最后一条在凌晨 07:40 左右中断，exit_code 非零，provider timeout 错误
**原因**: 每个 item 耗时过长（如 ~45s/item × 500 items），total runtime 超过 cron 框架忍耐极限
**修复**:
- 减少 `--limit` 分批次处理
- 加速单次调用（切换后端、减少 timeout）
- 或改用 `no_agent` + 短超时的串行 consume

### 4. API key 未配置导致 fallback 静默跳过

**症状**: 日志有 `minimax fallback skipped: MINIMAX_API_KEY not configured` 或 `xunfei backend skipped`
**修复**: 检查 `.env` 中对应 key 是否存在，以及环境变量是否透传到 Python 进程
