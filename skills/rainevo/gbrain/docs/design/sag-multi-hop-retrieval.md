# SAG（SQL-RAG）多跳检索 — 技术方案

> 引入 Rainevo/gbrain，作为子模块能力，不创建新 skill。

---

## 1. 设计目标

将 SAG 的三阶段 SQL JOIN 多跳检索能力嵌入现有搜索管道，使 gbrain 对结构化的事实关联查询（"A 公司投资的 B 公司的最新 MRR"）做出精确的 SQL JOIN 回答，而非依赖 embedding 相似性碰运气。

### SAG 三阶段

| 阶段 | 旧称 | 功能 |
|---|---|---|
| Stage 1 | 实体提取 + 向量找相似实体 + SQL JOIN | LLM 提取查询实体 → embedding 相似实体 → SQL 找关联事件 |
| Stage 2 | SQL 反向 JOIN，H=1 | entity→event→entity→event 跨 2 hop 扩展 |
| Stage 3 | 最终 rerank | 排序输出 |

---

## 2. 新增什么

### 2.1 新搜索模式：`sql_join`

在 `SearchMode` 中加入第四种模式 `sql_join`，与 `conservative / balanced / tokenmax` 并列。

决策依据（vs "仅在 tokenmax 下作为附加 stage"）：

- **独立 mode 胜出。** 原因：(1) SQL JOIN 多跳有独立的成本画像（LLM 实体提取调用 + SQL JOIN 查询，不经过 embedding rerank）；(2) 用户需要显式 opt-in，不应在 tokenmax 下静默触发；(3) `ModeBundle` 模式已有 6 次同类扩展先例（relational-recall, graph-signals, autocut 等），新增一个 bundle 是成熟模式。

### 2.2 新增管道 stage

在 `hybridSearch` 主路径中插入一个新的可选 RRF arm（第 5 臂），遵循 relational-recall 的 pattern：

```
keyword 臂  ─┐
vector   臂  ─┤
(relational 臂) ─┤  RRF 融合 → post-fusion → dedup → output
(sql_join 臂)  ─┘
```

### 2.3 新增配置项

在 `ModeBundle` 中加入：

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `sqlJoinEnabled` | boolean | conservative=false, balanced=false, tokenmax=false, **sql_join=true** | sql_join 模式专属臂 |
| `sqlJoinDepth` | number | 2 | 最大 hop 深度 (Stage 2, max 3) |
| `sqlJoinEntityBudget` | number | 5 | Stage 1 实体提取后最大候选实体数 |
| `sqlJoinResolveThreshold` | number | 0.75 | 实体解析最小 confidence 阈值 |

### 2.4 新增源文件

```
src/core/search/sql-join/
  ├── index.ts              # 入口: buildSqlJoinArm
  ├── entity-extract.ts     # Stage 1: LLM 实体提取 + embedding 相似
  ├── sql-traverse.ts       # Stage 1+2: SQL JOIN 遍历引擎
  ├── join-types.ts         # 类型定义
  └── __tests__/            # 测试
```

---

## 3. 数据层改造

### 3.1 新增表：`event_entity_links`

facts 表当前以 `entity_slug` 标识事实归属，但缺少 entity→entity 之间的事件-参与关系。新增表提供 JOIN 索引：

```sql
CREATE TABLE IF NOT EXISTS event_entity_links (
  id              BIGSERIAL PRIMARY KEY,
  source_id       TEXT NOT NULL DEFAULT 'default'
                  REFERENCES sources(id) ON DELETE CASCADE,
  event_slug      TEXT NOT NULL,      -- 事件页 slug
  entity_slug     TEXT NOT NULL,      -- 参与实体 slug
  role            TEXT,               -- 角色: 'investor','founder','customer','partner' 等
  -- 反向冗余，Layer 2 遍历用
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS eel_event_idx
  ON event_entity_links(source_id, event_slug);
CREATE INDEX IF NOT EXISTS eel_entity_idx
  ON event_entity_links(source_id, entity_slug);
-- Stage 2 关键: (entity_slug) → (event_slug) → (entity_slug)
-- 两个 index 覆盖双向遍历
```

**为什么不是 facts 表复用？**

facts 的 `entity_slug` 是事实归属方，不是事件-实体边。查询"entity A 参与了哪些事件"需要 facts 表的 `entity_slug` 列，但 "由事件找参与实体" 没有对称索引。`event_entity_links` 是人工抽取的显式边表，由事实抽取管道在运行 `facts-extractor` 时同步写入。

### 3.2 数据填充策略

| 策略 | 时序 | 说明 |
|---|---|---|
| 增量写入 | 在 `extract-facts.ts` 完成事实抽取后 | 事件类 fact (kind='event') 自动根据 entity_slug 插 event_entity_links |
| 全量回填 | `gbrain apply-migrations` + `gbrain reindex --event-links` | 扫描所有 `kind='event'` 的 facts 行重建链接 |
| 无迁移数据 | 新表 POSTGRES NULL → Stage 2 降级为 H=0（仅 Stage 1） | `sql-traverse.ts` 检查表是否存在并降级 |

### 3.3 现有 facts 表无需变更

facts 表的 `entity_slug`, `claim_metric`/`claim_value`/`claim_unit`/`claim_period`, `kind` 等列已满足 Stage 1 SQL JOIN 需求。新增 `event_entity_links` 表就够了。

---

## 4. 搜索管道扩展

### 4.1 hybridSearch 流程修改

在 `hybridSearch()` 中，对标 `buildRelationalArm` 的模式：

```
hybridSearch(engine, query, opts)
├── resolveSearchMode()
├── // [新增] sql_join arm 构建
│   if (resolvedMode.sqlJoinEnabled) {
│     sqlJoinArm = await buildSqlJoinArm(engine, query, {
│       sourceId, sourceIds,
│       depth: resolvedMode.sqlJoinDepth,
│       entityBudget: resolvedMode.sqlJoinEntityBudget,
│       resolveThreshold: resolvedMode.sqlJoinResolveThreshold,
│       onMeta: (meta) => emitMeta({ sqlJoinMeta: meta }),
│     });
│   }
├── keyword search
├── vector search
├── (relational arm, existing)
├── // [新增] sql_join 臂参与 RRF 融合
│   if (sqlJoinArm.length > 0) {
│     allArms.push(sqlJoinArm);
│     rrfWeights.push(SQL_JOIN_RRF_WEIGHT);  // 0.3 (保守)
│   }
├── RRF fusion
├── runPostFusionStages
├── dedup
└── return results
```

### 4.2 Stage 1 —— 实体提取 + SQL JOIN

```
buildSqlJoinArm Stage 1:
  1. LLM 调用（Haiku，~200 tokens 输入）
  输入: 原始 query + facts 表 schema 描述
  输出: JSON { entities: [{ name, slug?, metric?, filters? }] }
  成本: ~$0.0001/call

  2. 实体解析
  对每个未提供 slug 的实体，调用 resolveEntitySlugWithSource()
  confidence >= sqlJoinResolveThreshold 才保留

  3. 向量相似实体扩展
  对已解析实体，用 engine.getEntitiesByType() 或
  engine.searchVector(embedding(entityName), {type: 'person'|'company'})
  找前 N 个相似实体（N = entityBudget × 2）
  → 这一步复用 gbrain 已有的 embedding 通道

  4. SQL JOIN: entity → event
  SELECT f.id, f.entity_slug, f.fact, f.kind, f.claim_metric,
         f.claim_value, f.claim_unit, f.claim_period,
         eel.event_slug, eel.role
  FROM facts f
  JOIN event_entity_links eel ON eel.event_slug = ???  -- 事件页 slug
  WHERE f.entity_slug = ANY($1) AND f.expired_at IS NULL
    AND f.kind IN ('event', 'fact')
  ORDER BY f.valid_from DESC
  LIMIT $2

  注: 跨 source_id 时，每个 source 独立执行后合并

  5. 将结果 hydrate 为 SearchResult[]
```

### 4.3 Stage 2 —— 反向 JOIN H=1 扩展

```
  Stage 2 (on Stage 1 的结果):
  H=1: 对每个返回的 event_slug → 找参与该事件的其他实体 → 这些实体的其他事件
  ┌─────────────────────────────────────────────────────┐
  │ entity A ──(JOIN)──→ event │
  │ entity A ←──(JOIN)─── event (反向: A 还参与了什么)      │
  │             entity B ← event (同事件的其他参与者)        │
  │             entity B ──(JOIN)──→ event' (B 的其他事件)   │
  └─────────────────────────────────────────────────────┘

  SQL 实现:
  -- H=1 扩展: 先找事件，再找同事件的其他实体
  WITH seed_events AS (
    SELECT DISTINCT eel.event_slug
    FROM event_entity_links eel
    WHERE eel.entity_slug = ANY($1) AND eel.source_id = $2
  ),
  sibling_entities AS (
    SELECT DISTINCT eel2.entity_slug, eel2.event_slug
    FROM event_entity_links eel2
    JOIN seed_events se ON eel2.event_slug = se.event_slug
    WHERE eel2.entity_slug != ALL($1)
  ),
  sibling_facts AS (
    SELECT f.entity_slug, f.fact, f.claim_metric, f.claim_value,
           f.claim_unit, f.claim_period, f.valid_from,
           se2.event_slug AS via_event
    FROM facts f
    JOIN sibling_entities se2 ON f.entity_slug = se2.entity_slug
    WHERE f.expired_at IS NULL AND f.kind IN ('event', 'fact')
  )
```

### 4.4 Stage 3 —— Rerank

- 使用 `reranker_enabled` 中的 cross-encoder 通道（zerank-2），复用现有 rerank 管道
- 输入: Stages 1+2 所有 hydrated SearchResult
- 如果 reranker 未启用，回到 `sqlJoinDepth = 0` 级别排序（仅按 valid_from DESC + score）

### 4.5 回退策略

| 场景 | 行为 |
|---|---|
| `event_entity_links` 表不存在 | `buildSqlJoinArm` 返回空列表 + audit 记录 |
| LLM 实体提取失败 | 返回空列表 + audit 记录 |
| 实体解析失败（0 resolved） | 返回空列表 |
| embedding 服务超时 | 跳过相似实体扩展，仅用 LLM 提取的实体 |
| SQL JOIN 返回 0 行 | 返回空列表 |

---

## 5. 配置与灰度

### 5.1 Mode 定义

```typescript
// SearchMode 新增
export type SearchMode = 'conservative' | 'balanced' | 'tokenmax' | 'sql_join';

// ModeBundle 新增字段 (sql_join bundle)
sql_join: Object.freeze({
  ...tokenmax 的基座（高预算 + rerank on）,
  sqlJoinEnabled: true,
  sqlJoinDepth: 2,
  sqlJoinEntityBudget: 5,
  sqlJoinResolveThreshold: 0.75,
  expansion: false,      // SQL JOIN 替代 query expansion
  relationalRetrieval: true, // 与 relational 臂共存
})
```

### 5.2 灰度计划

| 阶段 | 范围 | 条件 |
|---|---|---|
| P0 内部 | 仅 `sql_join` 模式 | CLI `--mode sql_join`，MCP 禁用（安全） |
| P1 受控 | `balanced` 下追加 sqlJoin 作为 mode bundle override | 配置 `search.sql_join.enabled=true` |
| P2 默认 | `tokenmax` 下默认启用（opt-out） | 依赖 P1 无 regression |
| P3 全量 | 所有模式可单独启用 | 配置树 + per-call SearchOpts |

---

## 6. 接口定义

### 6.1 新增操作

```typescript
// src/core/operations.ts
// 新增 MCP 可用操作
'get_entity_links': {
  description: '获取事件-实体关联',
  input: { entity_slug: string; source_id?: string; depth?: number },
  output: SqlJoinResult,
}
```

### 6.2 类型

```typescript
// src/core/search/sql-join/join-types.ts
export interface SqlJoinOpts {
  sourceId?: string;
  sourceIds?: string[];
  depth: number;              // 0=仅Stage1, 1=Stage1+H=1, 2=H=2
  entityBudget: number;       // Stage1 最大候选实体
  resolveThreshold: number;   // 实体解析最小 confidence
  onMeta?: (meta: SqlJoinMeta) => void;
}

export interface SqlJoinMeta {
  fired: boolean;
  entities_extracted: number;
  entities_resolved: number;
  entities_similar_expanded: number;
  stage1_facts: number;
  stage2_facts: number;
  errored: boolean;
  duration_ms: number;
}

export interface SqlJoinRow {
  entity_slug: string;
  fact: string;
  kind: string;
  claim_metric?: string;
  claim_value?: number;
  claim_unit?: string;
  claim_period?: string;
  event_slug: string;
  role?: string;
  via_path: string;       // "direct" | "entity→event→entity"
  hop: number;
  valid_from: Date;
}
```

### 6.3 SearchOpts 新增字段

```typescript
// 已有 SearchOpts / HybridSearchOpts
interface SearchOpts {
  // ... existing ...
  // v0.44 (sag)
  sqlJoinEnabled?: boolean;       // per-call override
  sqlJoinDepth?: number;          // per-call override
}
```

---

## 7. 工作量评估

### Phase 1 — 基础管道（~3-4 天）

| 模块 | 工时 | 产出 |
|---|---|---|
| `SearchMode` 新增 + ModeBundle | 0.5d | `search/mode.ts` 变更 |
| `event_entity_links` 建表 + 迁移 | 0.5d | `migrations.ts` + `pglite-schema.ts` |
| `join-types.ts` 类型定义 | 0.5d | 接口 + 类型文件 |
| `buildSqlJoinArm` 空壳 + 全回退 | 0.5d | 安全接入 hybridSearch |
| RRF 融合接入（第 5 臂） | 0.5d | hybrid.ts 变更 |
| 单元测试 | 1d | Mode resolution + 空 arm 覆盖 |

### Phase 2 — Stage 1 实体提取 + SQL JOIN（~4-5 天）

| 模块 | 工时 | 产出 |
|---|---|---|
| `entity-extract.ts` LLM 调用 | 1d | Haiku 调用 schema |
| 实体解析集成 | 0.5d | `resolveEntitySlugWithSource` |
| 相似实体 embedding 扩展 | 0.5d | `engine.searchVector` 调用 |
| `sql-traverse.ts` Stage 1 SQL | 1d | facts JOIN event_entity_links |
| hydrate 为 SearchResult | 0.5d | 类型转换 |
| 集成测试 + 端到端 | 1d | 真实 query 验证 |

### Phase 3 — Stage 2 反向 JOIN H=1（~2-3 天）

| 模块 | 工时 | 产出 |
|---|---|---|
| `sql-traverse.ts` CTE 递归/H=1 | 1d | SQL WITH 递归查询 |
| 跨 source 合并 | 0.5d | 多 source_id 归并 |
| 深度限制 + 去重 | 0.5d | hop budget 防护 |
| 集成测试 | 0.5d | 多 hop 验证 |

### Phase 4 — 最终集成 + 灰度（~2-3 天）

| 模块 | 工时 | 产出 |
|---|---|---|
| 配置树 + `search.sql_join.*` 键 | 0.5d | `loadOverridesFromConfig` |
| 缓存键 hash 参与 | 0.5d | `KNOBS_HASH_VERSION` bump |
| `sqlJoinEnabled` per-call 线程 | 0.5d | 对齐 `relationalRetrieval` 模式 |
| 文档 + 灰度计划 | 0.5d | CLI doc + CHANGELOG |
| 端到端测试 | 0.5d | 真实 gbrain 场景 |

**总计：~11-15 人天**，分 4 个 Phase 可独立交付。

---

## 8. 风险和依赖

| 风险 | 影响 | 缓解 |
|---|---|---|
| **LLM 实体提取延迟** | Stage 1 增加 ~200-500ms | 使用 Haiku（<500ms），与 embedding 调用并行；同时暴露 timeout（默认 3s），超时降级为空臂 |
| **event_entity_links 表数据稀疏** | 新表在迁移后初始为空，Stage 2 不生效 | Phase 1 仅 Stage 1（depth=0）；提供 `gbrain reindex --event-links` 全量回填 |
| **SQL JOIN 性能** | H=2 可能产生笛卡尔积 | 每个 stage 加 LIMIT（entity_budget=5, fact_limit=20）；CTE 用 DISTINCT + 索引覆盖 |
| **跨 source 遍历** | 不同 source 的 entity_slug 可能冲突 | 每个 source 独立遍历，结果按 `{source_id, slug}` 复合键去重 |
| **与 relational-recall 的语义重叠** | 两个臂可能返回重复实体 | RRF 融合阶段天然去重；同时添加 `sql_join_source` 属性标记来源，formatter 可区分 |
| **迁移顺序** | 依赖 `extract-facts.ts` 注入 event_entity_links | 增量注入在下一次 facts 提取 cycle 自动写入；全量回填独立于主迁移 |

---

## 9. 非功能性

| 维度 | 预期 | 说明 |
|---|---|---|
| **延迟增加** | ~500ms-2s | LLM 提取 ~200-500ms + SQL JOIN ~50-200ms + embedding 相似实体 ~100-300ms；仅 sql_join 模式触发 |
| **增量写入** | 每 facts 抽取 cycle 额外 INSERT event_entity_links | < 20us/行，无影响 |
| **全量回填** | `gbrain reindex --event-links` 扫描全表 | 10 万 facts ~2-3s（单 source），可后台执行 |
| **存储** | event_entity_links 行数 ≈ facts 中 kind='event' × 平均 2-5 参与方 | ~2-5× facts 中 event 行数；10 万 event_facts × 3 = 30 万行，~50MB |
| **缓存兼容** | 新模式写新 cache key | `knobsHash` 含 `sqlJoinEnabled`；旧模式 cache 不变 |
