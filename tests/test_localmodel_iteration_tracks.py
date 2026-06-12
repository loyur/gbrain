import json
import re
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TRACKS = {
    "crawler-8b",
    "xuanwu-qwen36-27b-mtp",
    "smallcode-qwen36-27b-mtp",
    "smallcode-gemma4-12b-llama",
}
RETIRED_TRACKS = {"xuanwu-35b", "smallcode-coder14b", "smallcode-35b", "qingshe-smallcode-35b"}
ROLE_ROUTE_MODULES = {"smallcode-qwen36-27b-mtp", "smallcode-gemma4-12b-llama"}
INDEPENDENT_MODULES = {"crawler-8b", "crawler-8b-llama", "image-vlm", "gemma4-e4b-vlm"}


def _weekly_iteration_job() -> dict:
    fixture_path = WORKSPACE_ROOT / "tests" / "fixtures" / "localmodel_weekly_iteration_job.json"
    return json.loads(fixture_path.read_text(encoding="utf-8"))


def test_weekly_iteration_tracks_are_current_three_models():
    job = _weekly_iteration_job()
    message = job["payload"]["message"]
    active_track_block = message.split("附带健康检查：", 1)[0]
    active_tracks = set(re.findall(r"^\d+\. ([^：]+)：", active_track_block, flags=re.MULTILINE))

    assert active_tracks == EXPECTED_TRACKS
    assert active_tracks.isdisjoint(RETIRED_TRACKS)
    assert "llama-embedding" not in job["description"]
    assert "llama-embedding" not in active_tracks


def test_localmodel_registry_records_role_routes_and_independent_modules():
    registry_path = WORKSPACE_ROOT / "skills" / "localmodel" / "registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    models = registry["models"]

    role_route_modules = {
        name for name, item in models.items() if item["placement"] == "role_route"
    }
    assert role_route_modules == ROLE_ROUTE_MODULES
    assert models["smallcode-qwen36-27b-mtp"]["owner_agent"] == "qingshe"
    assert models["smallcode-qwen36-27b-mtp"]["max_tokens"] == 16384
    assert models["smallcode-qwen36-27b-mtp"]["request_timeout_seconds"] == 600
    assert models["smallcode-gemma4-12b-llama"]["owner_agent"] == "qingshe"
    assert models["smallcode-gemma4-12b-llama"]["runtime"] == "llama.cpp"
    assert models["smallcode-gemma4-12b-llama"]["endpoint"] == "http://127.0.0.1:18113/v1"
    assert models["smallcode-gemma4-12b-llama"]["max_tokens"] == 8192
    assert models["smallcode-gemma4-12b-llama"]["writes_files"] is True
    assert models["xuanwu-qwen36-27b-mtp"]["placement"] == "localmodel_module"
    assert models["xuanwu-qwen36-27b-mtp"]["owner_agent"] == "xuanwu"
    assert models["xuanwu-qwen36-27b-mtp"]["max_tokens"] == 32768

    for name in INDEPENDENT_MODULES:
        assert models[name]["placement"].startswith("localmodel_module")
        assert models[name]["owner_agent"] is None

    embedding = registry["external_modules"]["llama-embedding"]
    assert embedding["placement"] == "localmodel_module"
    assert embedding["owner_agent"] is None


def test_routing_doc_separates_role_routes_from_independent_modules():
    routing = (WORKSPACE_ROOT / "rules" / "routing.md").read_text(encoding="utf-8")

    assert "青蛇 simple/simple-code `smallcode-llama/gemma-4-12B-it-Q4_K_M.gguf`" in routing
    assert "青蛇 medium `smallcode-local/hermes-smallcode-qwen36-27b-mtp`" in routing
    assert "只读预处理走 `scripts/localmodel_assist.py`" in routing
    assert "localmodel 输出只作候选，正式角色必须自行验证" in routing
