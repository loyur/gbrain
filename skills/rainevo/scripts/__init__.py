"""rainevo scripts package — 编译管道与运维脚本。

整合自顶层 scripts/ 的编译管道组件（postcrawl_refine / wiki_compile_router /
daily_info_* / 重编译工具），统一归 rainevo 模块管理。

调用方式:
- 直接执行: python3 skills/rainevo/scripts/<name>.py
- 作为模块: from skills.rainevo.scripts import <name>  (需在 workspace root)
- CLI 入口: rainevo compile <subcommand>  (阶段5 整合后)
"""
