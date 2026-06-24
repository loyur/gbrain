# 审查回滚必要性分析

> 当 review_gate 以 PASS_WITH_NOTE 结论回滚部分文件时，大象需要评估回滚是否合理，以及是否应重新引入。

## 触发场景

- review_gate 输出 PASS (PASS_WITH_NOTE)，附带被回滚的文件列表
- 主公/用户问"研究这几个回滚的必要性"

## 分析四步

### 第一步：确定回滚前后状态基线
```bash
git log --oneline -1
git log --all --oneline --follow -- <file1> <file2> | head -10
git diff HEAD^..HEAD --stat
git diff HEAD -- <file>
```

### 第二步：按文件风险分级
- 🔴 高风险：编译/调度核心，耦合多个模块（如 compiler.py）→ 回滚合理
- 🟡 中风险：全局共享/配置（如 _shared.py, wiki_classification.yaml）→ 基本合理
- 🟢 低风险：独立工具/非核心（如 collect_finance_wiki_sources.py）→ 回滚偏保守但代价低

### 第三步：检查测试覆盖
有测试且失败 → 回滚正确；有测试且通过 → 可能过度；无测试 → 回滚合理。

### 第四步：评估代价
改动丢失需重开发；路径回退阻塞依赖方。可拆分：核心回滚+边缘保留。

## 实战：2026-06-24 wiki_manager 7 文件回滚
白虎 CRG+27B 审查回滚 7 个 wiki 文件（compiler.py, normalizers.py, _shared.py, ingest_news.py, cleanup_expired.py, collect_finance_wiki_sources.py, wiki_classification.yaml）。
分析结论：compiler.py+normalizers.py 是编译核心且无测试 → 回滚正确。collect_finance_wiki_sources.py 是 138 行简单采集器 → 回滚偏保守但代价可接受。
