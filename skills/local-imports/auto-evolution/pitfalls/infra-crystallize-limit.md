# AE-14: Crystallize `--conclusions` 最多 5 条原子结论（2026-06-20 收口实战）

## 症状

大象跑 `python3 -m skills.rainevo.cli crystallize --conclusions "<6 条 semicolon 分隔>"` 时，超出 5 条限制 → cli 报错 `{"ok": false, "error": "--conclusions 最多允许 5 条原子结论"}` → atoms **未**入 pending queue → 任务未真正 Crystallize 闭环。

症状对：
- cli 输出 `{"ok": false, "error": "--conclusions 最多允许 5 条原子结论"}`
- `atoms_added: 0`（**没**真入 queue）
- main 误以为 Crystallize 成功，实际 pending_fusion_write.jsonl 没新增

## 根因

cli `--conclusions` 解析 semicolon 分隔字符串成原子结论，超 5 条 → fail-closed。

## 修法/纪律

**Crystallize conclusions 严格 5 条以内**：

```python
# 反例（7 条超出）：
--conclusions "9 commits落地;2M残留;Ollama替代18088 dim=1536 PASS;新规派工后立即review+commit;剩余profiles/baihu 27 untracked;profiles/baihu/config.yaml M;hermes-cron-health-watcher SKILL.md M"

# 推荐（5 条精简 atom，每条 <120 字符）：
--conclusions "9 commits全部落地;2M残留a014db00含Pitfall 30 dispatcher SIGKILL+AE-9 mixed commit;Ollama替代18088 dim=1536 PASS(27B主动发现brief漏列的~/.gbrain/config.json);新规派工后立即review+commit全程验证;剩余profiles/baihu 27 untracked per .gitignore设计"
```

**5 条组织模板**：
1. **核心 commit / 落地状态**
2. **关键 pitfall / 教训**
3. **技术发现**
4. **流程 / 治理教训**
5. **剩余风险 / 待处理**

**预防**（跑 Crystallize 前数 semicolon）：
```bash
conclusions="<brief>"
n=$(echo "$conclusions" | grep -o ";" | wc -l)
[[ $n -le 4 ]] && echo "OK ≤ 5 atom conclusions" || echo "EXCEED $((n+1)) > 5 — trim!"
```

## 涉及文件

- `skills.rainevo.cli crystallize` — CLI 硬限制（未改，设计约束）
