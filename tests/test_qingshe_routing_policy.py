from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def test_low_end_qingshe_is_documented_before_qinglong_local_first():
    routing = (WORKSPACE_ROOT / "rules" / "routing.md").read_text(encoding="utf-8")

    qingshe_marker = "**低端明确执行 → 青蛇 12B SmallCode**"
    qinglong_marker = "**中高级 repo-contained 执行 → 青龙 27B local-first**"

    assert qingshe_marker in routing
    assert qinglong_marker in routing
    assert routing.index(qingshe_marker) < routing.index(qinglong_marker)


def test_qinglong_role_owns_27b_local_first_execution():
    roles = (WORKSPACE_ROOT / "rules" / "roles.md").read_text(encoding="utf-8")

    assert "27B + SmallCode + CodeGraph + Understand-Anything local-first" in roles
    assert "青蛇保留为 `12B + Ollama + SmallCode` 低端执行角色" in roles
