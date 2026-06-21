"""本地 L1 执行路由契约（原 test_qingshe_routing_policy.py）。

2026-06-21 角色合并（第二轮物理合并）：原「青蛇 qingshe」已物理合并进「白虎 baihu」，
profiles/qingshe/ 目录已删除。白虎单一 `baihu` profile：主模型 Kimi K2.7 Code（云端
opencode-go），fallback 本地 qwen27b（127.0.0.1:18085，本地兜底）。白虎同时承担审查与
原青蛇的 L1 执行职责，不再切换 profile。本测试断言的本地-first 路由语义不变——只把
「角色」主语从青蛇改为白虎，保留 smallcode-llama/qwen27b、smallcode-local/qwen27b、
27B llama.cpp MTP、12B 已下线 标记串。
"""

from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def test_low_end_local_execution_is_documented_before_medium_local_first():
    """白虎 L1 执行模式（qingshe profile）的 simple/simple-code 必须排在 medium 之前。

    本地-first 语义：低复杂度小修优先用 smallcode-llama/qwen27b，中等候选用
    smallcode-local/qwen27b；两档仍是本地 qwen27b（本地兜底）。
    """
    routing = (WORKSPACE_ROOT / "rules" / "routing.md").read_text(encoding="utf-8")

    local_simple_marker = "白虎 simple/simple-code `smallcode-llama/qwen27b`"
    local_medium_marker = "白虎 medium `smallcode-local/qwen27b`"

    assert local_simple_marker in routing
    assert local_medium_marker in routing
    assert routing.index(local_simple_marker) < routing.index(local_medium_marker)


def test_local_execution_role_owns_27b_local_first_execution():
    """白虎（L1 执行模式）拥有本地 27B SmallCode 执行：统一 27B MTP，12B 已下线。"""
    roles = (WORKSPACE_ROOT / "rules" / "roles.md").read_text(encoding="utf-8")

    assert "simple/simple-code/medium 统一走 27B llama.cpp MTP" in roles
    assert "12B 已下线" in roles


def test_local_execution_role_is_baihu_not_qingshe():
    """合并后白虎统一承接原青蛇的 L1 执行职责；roles.md 不再保留独立青蛇节，
    也不再有 qingshe profile（2026-06-21 第二轮物理合并，目录已删）。"""
    roles = (WORKSPACE_ROOT / "rules" / "roles.md").read_text(encoding="utf-8")

    # 青蛇作为独立角色节已并入白虎
    assert "## 青蛇" not in roles
    # 白虎主责含原青蛇的 L1 执行职责（单一 baihu profile，不再切换）
    assert "简单难度、范围清楚、repo-contained 的执行任务（原青蛇职责）" in roles
