# Rainevo Memory Provider 参考实现

> 基于 Hermes MemoryProvider ABC 的完整实现，使用 gbrain CLI 作为知识库后端。
> 实现仓库：`~/.hermes/plugins/rainevo/`
> Commit: `bba2d5fd feat(memory): add rainevo memory provider — auto RAG + auto capture`
> 配置 commit: `410acb9c chore(config): enable rainevo memory provider`

## 核心参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `_GBRAIN_TIMEOUT` | 10s | subprocess 超时 |
| `_MAX_CONTEXT_CHARS` | 2000 | prefetch context 预算（chars） |
| `_DEFAULT_QUERY_LIMIT` | 5 | 检索结果数 |
| `_SYNC_MIN_ASSISTANT_LEN` | 50 chars | 跳过过短的助手回复 |
| `_SYNC_MAX_CONTENT_LEN` | 20000 chars | 单轮捕获上限 |
| `_MAX_SESSION_SUMMARY_TURNS` | 40 | 会话结晶上限（轮数） |

## 实现要点

### 正向 RAG（prefetch + queue_prefetch）

```python
def prefetch(self, query, *, session_id=""):
    """返回缓存的 <rainevo-context> 块"""
    return self._cached_context or ""

def queue_prefetch(self, query, *, session_id=""):
    """后台线程调用 gbrain query"""
    def _run():
        results = _gbrain_query(query, limit=_DEFAULT_QUERY_LIMIT)
        ctx = _format_prefetch_context(results)
        self._cached_context = ctx
    threading.Thread(target=_run, daemon=True).start()

# 注入 context 格式
# <rainevo-context>
# Background context from the rainevo knowledge base.
# Use silently when relevant; do not force it into the conversation.
# - [slug] snippet...
# </rainevo-context>
```

### 反向记录（sync_turn）

```python
def sync_turn(self, user_content, assistant_content, *, session_id="", messages=None):
    if _is_trivial(assistant_content):
        return
    threading.Thread(target=self._sync_one,
                     args=(user_content, assistant_content), daemon=True).start()

def _sync_one(self, user_msg, asst_msg):
    slug = f"hermes-session/{_today_str()}"
    existing = _gbrain_get(slug)  # read
    turn_entry = _format_turn_entry(self._turn_count, user_msg, asst_msg)
    merged = existing + "\n\n" + turn_entry if existing else turn_entry  # merge
    _gbrain_capture(slug, merged)  # write
```

### 会话结晶（on_session_end）

```python
def on_session_end(self, messages):
    summary = _extract_session_summary(messages)  # 启发式提取
    slug = f"crystallization-{_short_sid(self._session_id)}"
    _gbrain_capture(slug, summary, page_type="crystallization")
```

### 工具暴露（get_tool_schemas）

两个工具：
- `rainevo_query` — 语义搜索知识库，返回 JSON 结果
- `rainevo_save` — 手动保存关键信息到知识库

### gbrain CLI 封装（所有调用 fail-open）

```python
def _run_gbrain(args, *, input_text=None, timeout=10):
    try:
        r = subprocess.run(["gbrain"] + args, input=input_text,
                          capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return -1, "", "gbrain not found"
    except subprocess.TimeoutExpired:
        return -2, "", "timeout"
    except Exception as exc:
        return -3, "", str(exc)
```

## 验证结论

见 `references/rainevo-write-verification-2026-06-20.md`。

关键数据：
- put 创建: 1.542s / 覆盖: 0.861s / 相同 skip: 0.536s
- capture: 0.902s
- query 召回: ~1.0s
- 写入→可检索总链路: ~1.5s（嵌入内联）

## CLI 子命令

```python
# cli.py 提供:
# hermes rainevo status  — 显示 provider 状态
# hermes rainevo test    — 运行快速功能测试
```

## 清理须知

put/capture 同时写 DB + 磁盘 `.md`（write-through）。清理时必须双清：

```bash
gbrain delete <slug>                           # DB soft-delete
rm ~/.hermes/skills/rainevo/memory/MacClaw/<slug>.md  # 磁盘文件
```

否则下次 `gbrain sync` 可能从残留文件复活页面。
