# postcrawl_refine.py 积压处理 & 多模型路由（2026-06-26）

> 2026-06-26 发现 28,374 条积压（ID 3001~123660），处理需 12-16h。主公提出分包按难度路由方案。
> 同日下午完善了模型 key 真相源和 _load_env_var 查找路径。

## 路由矩阵变更（2026-06-26 下午）

**主公指出：`subdir_path.mkdir(parents=True, exist_ok=True)` 会自动创建不存在的目录，视为 bug。**

**删除两条硬编码（它们对应目录在 macraw/finance/raw/ 中不存在）：**
- `({"jiuyan"}, set(), "韭研公社")` — jiuyan 数据不再强制进不存在目录
- `({"jinfutou_zsxq"}, set(), "金斧头")` — jinfutou 不再强制进不存在目录

**jiuyan 新逻辑（根据 category 匹配已有目录）：**
```python
existing_dirs = {"AI板块", "AI算力", ..., "市场热点", "个股分析", ..., "雪球"}
if "jiuyan" in source or "韭研" in source:
    if category and category in existing_dirs:
        return category
    return "其他新闻"
```

**jinfutou 新逻辑：**
```python
if "jinfutou" in source or "金斧头" in source:
    return "其他新闻"
```

## 多模型路由

### 困难度判断（纯规则，不调 LLM）

```python
def classify_difficulty(item: dict) -> str:
    lp = item.get("_preprocess") or {}
    if lp.get("summary"):
        return "skip_llm"      # 已有预摘要，跳过 LLM
    content = (item.get("content") or "")
    content_len = len(content)
    if content_len < 200:
        return "easy"          # 讯飞 astron-code-latest
    elif content_len < 1000:
        return "medium"        # glm-4.7
    else:
        return "hard"          # deepseek-v4-flash
```

### 模型选择

| 等级 | 条件 | 模型 | 备注 |
|------|------|------|------|
| skip_llm | 已有预摘要 summary | 不调 API | 直接取 `lp["summary"]`，~0ms |
| easy | 内容 <200 chars | 讯飞 astron-code-latest | 需 `XUNFEI_API_KEY` |
| medium | 200-1000 chars | glm-4.7 (zai) | 从 `auth.json credential_pool.zai` 取 zcode-coding-plan token |
| hard | >1000 chars | deepseek-v4-flash | 始终可用 |

### Fallback 链

```
讯飞 → glm-4.7 → deepseek-v4-flash → None
```

每级失败自动向下级 fallback。模型 key 不存在时直接跳过，不会硬抛异常。

### API Key 真相源（重要！2026-06-26 下午踩坑记录）

**`_load_env_var()`** 函数按以下顺序查找 key：
1. `os.environ`（进程环境变量）
2. `skills/SupremeFormless/.env`（项目 .env）
3. `WORKSPACE_ROOT/.env`（workspace 根 .env）—— ⬅️ 2026-06-26 修复新增

| 模型 | env var 名 | 实际位置 | 注意 |
|------|-----------|---------|------|
| 讯飞 astron | `XUNFEI_API_KEY` | **`~/.hermes/.env`**（workspace 根 .env） | 不在 SupremeFormless/.env 中 |
| glm-4.7 | 无 env var | **`~/.hermes/auth.json` credential_pool.zai** | 用 `zcode-coding-plan` 的 `access_token` + `open.bigmodel.cn` base_url |
| deepseek | `DEEPSEEK_API_KEY` | `skills/SupremeFormless/.env` | 稳定可用 |

**glm-4.7 使用 auth.json credential 的代码片段：**
```python
auth_path = WORKSPACE_ROOT / "auth.json"
auth_data = json.loads(auth_path.read_text())
zai_creds = auth_data.get("credential_pool", {}).get("zai", [])
for cred in zai_creds:
    token = cred.get("access_token")
    base = cred.get("base_url", "")
    if token and "open.bigmodel.cn" in base:
        # 用 zcode-coding-plan 的 token 调 glm-4.7
        result = _urllib_chat_completion(base_url=base, api_key=token, model="glm-4.7", ...)
        break
```

**⚠️ zai credential_pool 有两个条目：**
- `zcode-coding-plan`（priority 0）：access_token 有效 + base_url `open.bigmodel.cn` → **可用**
- `GLM_API_KEY`（priority 1）：source=env:GLM_API_KEY + base_url `api.z.ai` → 不同 endpoint，**不要混用**

## 积压恢复操作

### 检查积压
```sql
SELECT COUNT(*) FROM news_data WHERE id > <marker_id>;
SELECT MAX(id) FROM news_data;
```

### 手工全量跑
```bash
rm -f /tmp/hermes-postcrawl-refine.lock   # 清理残留锁
cd /Users/loyuruan/.hermes
./venvs/no-agent-runtime/bin/python scripts/postcrawl_refine.py \
  --window manual-backlog --limit 30000
```

### 验证路由不越界
```bash
# 确认没有写入不存在的目录
ls -la skills/rainevo/memory/macraw/finance/raw/
# 检查最新 marker
cat state/refine/marker.json
```

### 对积压性能影响

| 类别 | 条数（28,374 总） | 摘要方式 | 时间 |
|------|------------------|----------|------|
| skip_llm | 10,574 (37%) | 直接路由 | ~2min |
| 需 LLM | 17,800 (63%) | 分级调用 | ~5-7h |
| **总计** | **28,374** | | **~5-7h** |

### 注意
- dry-run 也会创建锁文件，完成后需手动清理
- Wiki compile 对大批次可能超时（~600s 限制），不影响 marker 更新
- 每跑完全量后 marker 更新到 max_id，后续 cron 增量正常
