#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SupremeFormless project shared settings."""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Dict

import urllib.parse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
SKILLS_ROOT = WORKSPACE_ROOT / 'skills'
SUPREMEFORMLESS_MODULES = PROJECT_ROOT / 'modules'
ENV_FILE = PROJECT_ROOT / '.env'

TUSHARE_URL = 'https://api.tushare.pro'
DEFAULT_DB_CONFIG = {
    'host': '127.0.0.1',
    'port': 5432,
    'dbname': 'supremeformless',
    'user': 'loyuruan',
    'password': '',
}


def ensure_project_paths() -> Path:
    """确保项目根目录已加入 sys.path，返回项目根目录。"""
    import sys

    project_root = str(PROJECT_ROOT)
    workspace_root = str(WORKSPACE_ROOT)
    skill_modules = str(SUPREMEFORMLESS_MODULES)

    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    if workspace_root not in sys.path:
        sys.path.insert(0, workspace_root)
    if SUPREMEFORMLESS_MODULES.exists() and skill_modules not in sys.path:
        sys.path.insert(0, skill_modules)
    return PROJECT_ROOT


def _strip_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


@lru_cache(maxsize=1)
def load_project_env() -> Dict[str, str]:
    """从 .env 文件加载环境变量（级联优先级：SupremeFormless > workspace）。"""
    env_map: Dict[str, str] = {}
    # 先加载 workspace/.env（低优先级，仅在不冲突时注入）
    workspace_env = WORKSPACE_ROOT / ".env"
    if workspace_env.exists():
        for raw_line in workspace_env.read_text(encoding='utf-8').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            if not key:
                continue
            env_map.setdefault(key, _strip_env_value(value))
    # 再加载 SupremeFormless/.env（高优先级，覆盖 workspace）
    if ENV_FILE.exists():
        for raw_line in ENV_FILE.read_text(encoding='utf-8').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            if not key:
                continue
            env_map[key] = _strip_env_value(value)

    for key, value in env_map.items():
        if value:  # 跳过空值，避免覆盖级联兜底的有效值
            os.environ[key] = value
    return env_map


load_project_env()


# ── ~/.hermes/smtp.json 配置缓存（集中凭证管理）──
_smtp_config_cache: Dict[str, str] | None = None


def _load_smtp_config() -> Dict[str, str]:
    """从 ~/.hermes/smtp.json 读取 SMTP 配置，映射为 SMTP_* 环境变量风格。

    配置文件格式（JSON）:
    {
      "host": "smtp.qq.com",
      "port": 465,
      "use_ssl": true,
      "user": "xxx@qq.com",
      "password": "授权码",
      "from_name": "",
      "from_addr": "xxx@qq.com",
      "to": "收件人@example.com"
    }
    """
    global _smtp_config_cache
    if _smtp_config_cache is not None:
        return _smtp_config_cache

    config_path = Path.home() / '.hermes' / 'smtp.json'
    mapping: Dict[str, str] = {}
    try:
        import json
        smtp = json.loads(config_path.read_text(encoding='utf-8'))
        if smtp:
            mapping['SMTP_HOST'] = smtp.get('host', '')
            mapping['SMTP_PORT'] = str(smtp.get('port', '465'))
            mapping['SMTP_USE_SSL'] = '1' if smtp.get('use_ssl', True) else '0'
            mapping['SMTP_USER'] = smtp.get('user', '')
            mapping['SMTP_PASS'] = smtp.get('password', '')
            mapping['SMTP_PASSWD'] = smtp.get('password', '')
            mapping['SMTP_FROM'] = smtp.get('from_addr', '') or smtp.get('user', '')
            mapping['REPORT_EMAIL_FROM'] = smtp.get('from_addr', '') or smtp.get('user', '')
            mapping['REPORT_EMAIL_TO'] = smtp.get('to', '')
    except Exception:
        pass  # 配置文件不存在或解析失败，回退到 .env

    _smtp_config_cache = mapping
    return mapping


def get_setting(name: str, default: str = '') -> str:
    # SMTP 相关配置优先从 ~/.hermes/smtp.json 读取
    if name.startswith('SMTP_') or name.startswith('REPORT_EMAIL_'):
        smtp_cfg = _load_smtp_config()
        if name in smtp_cfg and smtp_cfg[name]:
            return smtp_cfg[name]
    load_project_env()
    return os.environ.get(name, default)


def _looks_like_tushare_token(token: str) -> bool:
    return len(token.strip()) >= 20


def _read_keychain_secret(*, service: str, account: str | None = None) -> str:
    cmd = ['security', 'find-generic-password', '-s', service]
    if account:
        cmd.extend(['-a', account])
    cmd.append('-w')
    try:
        result = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=3)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def _read_tushare_token_from_keychain() -> str:
    for service, account in (
        ('supremeformless', 'TUSHARE_TOKEN'),
        ('d' + 'xwx', 'TUSHARE_TOKEN'),
        ('TUSHARE_TOKEN', None),
        ('tushare', 'TUSHARE_TOKEN'),
    ):
        token = _read_keychain_secret(service=service, account=account)
        if _looks_like_tushare_token(token):
            return token
    return ''


def get_db_config() -> Dict[str, object]:
    return {
        'host': get_setting('DB_HOST', str(DEFAULT_DB_CONFIG['host'])),
        'port': int(get_setting('DB_PORT', str(DEFAULT_DB_CONFIG['port']))),
        'dbname': get_setting('DB_NAME', str(DEFAULT_DB_CONFIG['dbname'])),
        'user': get_setting('DB_USER', str(DEFAULT_DB_CONFIG['user'])),
        'password': get_setting('DB_PASSWORD', str(DEFAULT_DB_CONFIG['password'])),
    }


DB_CONFIG = get_db_config()


def get_db():
    import psycopg

    return psycopg.connect(**get_db_config())


def get_db_url() -> str:
    cfg = get_db_config()
    password = urllib.parse.quote(str(cfg.get('password', '')), safe='') if cfg.get('password') else ''
    password_part = f":{password}" if password else ''
    return f"postgresql://{cfg['user']}{password_part}@{cfg['host']}:{cfg['port']}/{cfg['dbname']}"


def get_tushare_token() -> str:
    token = get_setting('TUSHARE_TOKEN', '').strip()
    if _looks_like_tushare_token(token):
        return token
    keychain_token = _read_tushare_token_from_keychain()
    if keychain_token:
        os.environ['TUSHARE_TOKEN'] = keychain_token
        return keychain_token
    if token:
        raise RuntimeError("TUSHARE_TOKEN 配置值无效")
    raise RuntimeError("TUSHARE_TOKEN 环境变量未设置")


# 延迟加载：不在导入时立即获取 token，避免模块级副作用
TOKEN = None

def _get_token() -> str:
    global TOKEN
    if TOKEN is None:
        TOKEN = get_tushare_token()
    return TOKEN

