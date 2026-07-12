"""SupremeFormless LLM entrypoints.

统一走 rainevo 的 llm_config（cloud-only 链 + route 路由），不再走本地 27B。
rainevo 不可用时 fallback 到本地 caller（standalone 运行场景）。
"""

try:
    from skills.rainevo.core.llm_config import call_llm, call_llm_str, get_llm_config
except ImportError:
    from .caller import call_llm, call_llm_str, get_llm_config

__all__ = ["call_llm", "call_llm_str", "get_llm_config"]
