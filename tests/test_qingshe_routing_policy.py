from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def test_low_end_qingshe_is_documented_before_qinglong_local_first():
    routing = (WORKSPACE_ROOT / "rules" / "routing.md").read_text(encoding="utf-8")

    qingshe_marker = "青蛇 simple/simple-code `smallcode-llama/gemma-4-12B-it-Q4_K_M.gguf`"
    qinglong_marker = "青蛇 medium `smallcode-local/hermes-smallcode-qwen36-27b-mtp`"

    assert qingshe_marker in routing
    assert qinglong_marker in routing
    assert routing.index(qingshe_marker) < routing.index(qinglong_marker)


def test_qinglong_role_owns_27b_local_first_execution():
    roles = (WORKSPACE_ROOT / "rules" / "roles.md").read_text(encoding="utf-8")

    assert "simple/simple-code 走 12B llama.cpp MTP" in roles
    assert "medium 走 27B llama.cpp MTP" in roles
