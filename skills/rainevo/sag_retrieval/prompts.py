ENTITY_EXTRACT_PROMPT = """你是一个实体提取助手。从以下查询中提取关键实体名称（人名、公司名、概念名等），
用于在知识库中进行多跳检索。

输出格式（严格 JSON，无额外说明）：
```json
{{
  "entities": [
    {{"name": "实体名", "slug": null, "domain": null}},
    ...
  ]
}}
```

如果实体已有已知 slug（知识库页面标识符），可填写 slug；否则留 null。
domain 可选（如 "finance", "ai", "reading"）。

查询：
{query}
"""

__all__ = ["ENTITY_EXTRACT_PROMPT"]
