# [!gap] 占位符批量补填策略（方案 A+C）

## 背景

macwiki/finance/ 下大量个股/行业 wiki 页面因 LLM 编译时素材不足产生 `[!gap]` 占位符。2026-07-01 扫描发现 **853 个文件 / 1,790 个 gap**（占个股页 25.4%）。

## Gap 分类

| 类型 | 占比 | 示例 | 处理方式 |
|------|------|------|---------|
| **A 纯模板占位** | 76.3% | `> [!gap] 素材不足，缺少业务构成...` | 批量替换为 `> [!data_missing] 当前素材中未收录该章节数据，待补充。` |
| **B 有具体提示** | 23.7% | `> [!gap] 仅有市值与股权激励考核指标` | 保留原样，人工补填 |

## 标准 5 段式 gap 分布

个股页面（canonical_stock）：
- 一、这家公司靠什么赚钱？— A 类（业务描述）
- 二、现在赚得怎么样？— B 类（财务解读）
- 三、未来增长点在哪？— C 类（增长驱动）
- 四、有什么风险？— D 类（风险提示）
- 五、现在值得关注吗？— E 类（投资判断）

## 执行方案 A: 批量替换

### 条件
- 纯模板 gap（76.3%）：匹配模式 `> [!gap] 素材不足，缺少...`
- 有提示的 gap（23.7%）：保留不动

### 脚本
`scripts/patch_macwiki_gaps.py` — 支持 `--dry-run` 预览模式：
```bash
cd ~/.hermes && python3 scripts/patch_macwiki_gaps.py --dry-run  # 预览
python3 scripts/patch_macwiki_gaps.py                             # 执行
```

### 效果（2026-07-01 实战）
- 1,365 个纯模板 `[!gap]` → `> [!data_missing] 当前素材中未收录该章节数据，待补充。`
- 425 个有具体提示的 gap → 保留原样
- 涉及 749 个文件修改，291 个文件保留具体 gap
- 脚本新增入库：`scripts/patch_macwiki_gaps.py`

## 执行方案 C: 分批人工补填

### 优先级
1. **P0**: 持仓股 gap（用户关注的股票）
2. **P1**: 有 raw 素材但未被 LLM 提取的个股
3. **P2**: 行业/宏观笔记截断 gap（通常 1-2 个）
4. **P3**: 完全无 raw 素材支撑的个股
5. **P4**: 退市股/ST 股（12+ gap，价值低）

### 补填原则
- 有 raw 素材的 → 提取具体证据填充
- 有财务数据表格的 → 补充业绩解读
- 确实无数据的 → 改为 `[!data_missing]` 并说明缺失原因
- 不改前 20% 的基本面/业务描述 gap（需人工考证）

### 批量处理（持仓股类）
- 先用 `search_files` 找出持仓股页面
- 读 raw 素材（`macraw/finance/个股分析/` 或 `finance/raw/个股分析/`）
- 用已有数据填充 gap
- 无 raw 素材的 → 改为精确的 [!data_missing] 说明

### 辅助脚本
- `scripts/analyze_gaps.py` — 扫描全部 gap 分类统计
- `scripts/generate_priority_list.py` — 按 gap 数降序输出待处理清单
- `scripts/patch_macwiki_gaps.py` — 批量替换工具

### 收口
每批完成后 review gate + commit：
```bash
cd ~/.hermes && bash scripts/review_gate.sh
```

## 持仓股补填案例（2026-07-01 实战）

| 股票 | Gap 数 | 操作 |
|------|--------|------|
| 一品红 300723.SZ | 1 | 保留说明（仅有市值+股权激励数据） |
| 九丰能源 605090.SH | 0 | ✅ 无 gap |
| 酷特智能 300840.SZ | 0 | ✅ 无 gap |
| 品高股份 688227.SH | 3 → 0 | ✅ 填充国产算力/Token标准化/昇腾证据 |
| 高测股份 688556.SH | 0 | ✅ 无 gap |

## 长期建议

- 改进编译 prompt 使 LLM 减少无意义 gap 生成
- 对反复出现 gap 的 raw 源补充数据采集
- 新建 `scripts/batch_fill_gaps.py` 定期扫描补填
