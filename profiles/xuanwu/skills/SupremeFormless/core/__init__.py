"""SupremeFormless core 兼容导出层。"""

from .settings import (
    DB_CONFIG,
    DEFAULT_DB_CONFIG,
    TUSHARE_URL,
    ensure_project_paths,
    get_db,
    get_db_config,
    get_db_url,
    get_setting,
    get_tushare_token,
    load_project_env,
)

# Keep package import side-effect free. Runtime callers that need the token
# should call get_tushare_token()/_get_token() explicitly.
TOKEN = None


class Config:
    """兼容旧版 common.Config 调用方式。"""

    @staticmethod
    def get_db_url() -> str:
        return get_db_url()

    @staticmethod
    def get_tushare_token() -> str:
        return get_tushare_token()


__all__ = [
    "Config",
    "DB_CONFIG",
    "DEFAULT_DB_CONFIG",
    "TOKEN",
    "TUSHARE_URL",
    "ensure_project_paths",
    "get_db",
    "get_db_config",
    "get_db_url",
    "get_setting",
    "get_tushare_token",
    "load_project_env",
]
