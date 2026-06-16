"""三维评分模块入口（SupremeFormless）。

保持包级导入轻量，避免在 `import three_dimension` 时强制加载 TA-Lib、数据库等
可选运行时依赖。需要具体评分能力时请直接导入对应子模块。
"""

__all__ = [
    "batch_scoring",
]
