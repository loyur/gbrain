#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Portfolio Risk CLI — 持仓组合风险评估入口。

用法: python cli.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from analysis.portfolio_risk import main_analysis


def main():
    result = main_analysis()
    print(result)


if __name__ == "__main__":
    main()
