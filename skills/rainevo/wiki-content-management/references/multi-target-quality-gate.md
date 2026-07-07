# Multi-Target Quality Gate — Scoring Reference

## Location

`~/.hermes/skills/rainevo/wiki_manager/multi_target.py`

- `_quality_score(body, fm) → tuple[str, float]` (line ~750)
- Gate integrated at `resolve_multi_targets()` (line ~890)

## Scoring Architecture

### 4 Dimensions (max 10.0 total)

| # | Dimension | Max | Signal sources |
|---|-----------|-----|----------------|
| 1 | **Info density** | 4.0 | Stock codes `\d{6}\.(SH\|SZ\|BJ)`, ≥4-digit numbers, financial/institution terms (研报/券商/营收/净利润/PE/PB/涨停等) |
| 2 | **Stock association** | 3.0 | Title match → 2.5, body match → 1.5, untracked code → 0.5 |
| 3 | **Concept coverage** | 2.0 | ~70 keywords, 0.4 per unique keyword, deduped |
| 4 | **Timeliness / density** | 1.0 | <50ch + no title signal → 0, <50ch + title signal → 0.5, 50-200ch → 0.7, 200-500ch → 0.9, ≥500ch → 1.0 |

### Grading (normalized = total / 10.0)

| Normalized | Grade | Behavior | Threshold |
|------------|-------|----------|-----------|
| ≥0.30 | **high** | Proceed to LLM entity recognition → multi-target compile | 0.5 |
| ≥0.12 | **medium** | Return [], caller falls back to single-target compile (青龙) | 0.7 |
| <0.12 | **low** | Return [], caller falls back to mechanical append | 1.0 |

### Scoring Formula (Python pseudocode)

```python
def _quality_score(body, fm):
    info = 0.0
    codes = re.findall(r'\d{6}\.(SH|SZ|BJ)', body, re.I)
    info += min(len(codes) * 1.5, 3.0)
    info += min(len(re.findall(r'\d{4,}', body)) * 0.3, 1.5)
    for pat in INSTITUTION_PATTERNS:  # 研报/券商/分析师/评级/目标价/营收/净利润/etc
        if re.search(pat, body): info += 0.3
    info = min(info, 4.0)

    stock = 0.0
    if any(e in title for e in TRACKED): stock = 2.5
    elif any(e in body for e in TRACKED): stock = 1.5
    elif codes: stock = 0.5
    stock = min(stock, 3.0)

    conc = min(len(set(k for k in CONCEPT_KWS if k in combined)) * 0.4, 2.0)

    time = 1.0
    title_sig = any(e in title for e in TRACKED) or any(k in title for k in CONCEPT_KWS)
    if len(body) < 50: time = 0.5 if title_sig else 0.0
    elif len(body) < 200: time = 0.7
    elif len(body) < 500: time = 0.9

    score = info + stock + conc + time
    norm = score / 10.0
    grade = 'high' if norm >= 0.30 else 'medium' if norm >= 0.12 else 'low'
    return grade, (0.5 if grade == 'high' else 0.7 if grade == 'medium' else 1.0)
```

## Tracked Entities (`_TRACKED_ENTITIES`)

Current tracked portfolio/priority stocks (2026-07-07 snapshot):

高测股份, 九丰能源, 酷特智能, 佳创视讯,
华邦健康, 上海银行, 柳工,
中科曙光, 澜起科技, 立讯精密, 蓝思科技,
工业富联, 中际旭创, 新易盛, 天孚通信,
沪电股份, 胜宏科技, 东山精密, 鹏鼎控股,
深南电路, 景旺电子, 兴森科技

**Update policy**: Edit `_TRACKED_ENTITIES` in `multi_target.py` when portfolio changes. All entity names are checked as substring matches against title (2.5× weight) and body (1.5×).

## Concept Keywords (`_QUALITY_CONCEPT_KEYWORDS`)

~70 keywords covering: 碳化硅/SiC, CPO, 商业航天, 低空经济, eVTOL, 人形机器人, 量子计算, 固态电池, 钠离子电池, 钙钛矿, HBM, 先进封装, CoWoS, AI算力, 数据中心, 光模块, 液冷, 信创, 国产替代, 半导体, 芯片, 光刻机, 华为产业链, 苹果产业链, 特斯拉产业链, 新能源, 光伏, 风电, 储能, 电网, 特高压, 新能源汽车, 智能驾驶, 自动驾驶, 机器人, 工业母机, 军工, 大飞机, C919, 卫星互联网, 星链, 6G, AI应用, 大模型, 多模态, Sora, GPT, 鸿蒙, 欧拉, 昇腾, 鲲鹏, 创新药, 中药, 医疗器械, CXO, 房地产, 城中村改造, 化债, 特别国债, 专项债, 消费品以旧换新, 设备更新, 出海, 一带一路

## Calibration History

Thresholds tuned 2026-07-07 against 12 test scenarios:

| Scenario | Body | Length | Expected | Got |
|----------|------|--------|----------|-----|
| Flash news | 快讯：沪指翻红 | 7 | low | ✓ |
| Short SiC fragment | 碳化硅产业链…多家企业布局 | 17 | low | ✓ |
| Empty | '' | 0 | low | ✓ |
| Concept in title only | 今天有消息 + 碳化硅行业跟踪 | 8 | low | ✓ |
| Long SiC thematic (no stock) | 碳化硅是第三代半导体。×30 | 330 | medium | ✓ |
| Tracked in body (no context) | 只是正文提到了高测股份 | 11 | medium | ✓ |
| Thematic + tracked stock | CPO+中际旭创+研报+200亿 | 58 | high | ✓ |
| Stock code + 研报 | 300750.SZ年报+研报+评级 | 40 | high | ✓ |
| Tracked + code + numbers | 688556.SH营收28.5亿+净利润4.2亿 | 38 | high | ✓ |
| Tracked in title | 九丰能源业绩预增 (in title) | 10 | high | ✓ |
| Untracked code + 研报 | 688556.SH+研报+评级+目标价 | 38 | high | ✓ |
| Short tracked + code | 高测股份688556.SH | 13 | high | ✓ |

## Key Design Decisions

1. **Title carries 2.5× weight in stock dimension** — a brief body with portfolio stock in title should still trigger LLM work. Body-only mentions (no context) → medium because the body has no actionable info.
2. **Time penalty is mild for short bodies with title signal** — real news arrives in short bursts. Only pure flash noise (<50ch, no entity/concept match) gets time=0.
3. **Concept keywords are deduped** (0.4 per unique keyword) — prevents a 30-line thematic article from over-scoring on one concept.
4. **No LLM call inside the quality gate** — pure regex + set membership, ~0.01ms per call.
5. **`resolve_multi_targets()` returns `[]` for low/medium** — the caller (`batch.py:713`) checks `if len(targets) > 1` before dispatching multi-target, so `[]` naturally falls through to the single-target compile path. Zero caller changes needed.
