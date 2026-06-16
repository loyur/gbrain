# factor_lab — 因子库

基于 GTJA / Kakushadze 101 Formulaic Alphas，精选 10 个 MVP 因子。

## 模块结构

```text
factor_lab/
├── SKILL.md            # 本说明文档
└── alpha_zoo/
    └── registry.py     # 因子注册中心 + 10 个 MVP 实现
```

## 接口

| 函数 | 说明 |
|------|------|
| `compute_alpha(name, **kwargs)` | 按名称调用因子，返回标准化信号 (-1 ~ +1) |
| `list_alphas()` | 列出所有注册因子 |
| `evaluate_factor(name, data)` | 简单因子评价（Rank IC、方向、波动率） |

## 10 个 MVP 因子

| 名称 | 逻辑 | 输入 |
|------|------|------|
| alpha001 | Ts_ArgMax 动量极值 | close |
| alpha003 | 成交量确认的开盘突破 | OHLCV + VWAP |
| alpha004 | TS_Rank 动量累计 | close |
| alpha006 | 量价组合日内强度 | OHLCV |
| alpha008 | RSI 高位+量增确认 | close, volume |
| alpha012 | 动量/波动率调整 | close, high, low |
| alpha014 | AO 类量价确认 | high, low, close |
| alpha020 | VWAP 偏离 | close, vwap |
| alpha021 | 成交量加权动量 | close, volume |
| alpha034 | 日内强度+隔夜缺口 | OHLCV |

## 使用示例

```python
from analysis.factor_lab.alpha_zoo.registry import compute_alpha, list_alphas, evaluate_factor
import pandas as pd

data = pd.DataFrame(...)  # 含 close/high/low/open/volume/vwap 列
signal = compute_alpha("alpha001", close=data["close"])
eval_result = evaluate_factor("alpha001", data)
```

## 禁止事项

- 不引入 TA-Lib 依赖
- 不妨未来函数（财报因子需按披露日对齐）
- 不直接调用第三方因子数据库
