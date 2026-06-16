"""sf.core.exceptions — 通用异常层级。

所有自定义异常从此模块导出，其他模块统一引用。
"""

from __future__ import annotations


class DxwxError(Exception):
    """SupremeFormless 体系根异常。"""

    def __init__(self, message: str = "", *, code: str | None = None):
        super().__init__(message)
        self.code = code or self.__class__.__name__


class DataNotFoundError(DxwxError):
    """请求的数据不存在（数据库/API 均可复用）。"""

    def __init__(self, entity: str, key: str = "", **kwargs: object):
        msg = f"{entity} not found" + (f": {key}" if key else "")
        super().__init__(msg, **kwargs)
        self.entity = entity
        self.key = key


class InvalidCodeError(DxwxError):
    """股票代码格式不合法。"""

    def __init__(self, raw_code: str, **kwargs: object):
        super().__init__(f"invalid stock code: {raw_code!r}", **kwargs)
        self.raw_code = raw_code


class ConfigError(DxwxError):
    """配置缺失或无效。"""


class CrawlerError(DxwxError):
    """爬虫 / 数据采集失败。"""


class ScoringError(DxwxError):
    """评分计算失败。"""


class DatabaseError(DxwxError):
    """数据库操作失败。"""

    def __init__(self, message: str = "", *, original: Exception | None = None, **kwargs: object):
        super().__init__(message, **kwargs)
        self.original = original


# ---------------------------------------------------------------------------
# 方便一次性导出
# ---------------------------------------------------------------------------
__all__ = [
    "DxwxError",
    "DataNotFoundError",
    "InvalidCodeError",
    "ConfigError",
    "CrawlerError",
    "ScoringError",
    "DatabaseError",
]
