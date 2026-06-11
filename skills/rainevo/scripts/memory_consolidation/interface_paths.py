from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[4]  # scripts/memory_consolidation -> workspace root


def get_rainevo_state_dir() -> Path:
    return WORKSPACE / "state" / "rainevo"


def get_fusion_pending_queue() -> Path:
    return get_rainevo_state_dir() / "pending_fusion_write.jsonl"


def get_fusion_processed_queue() -> Path:
    return get_rainevo_state_dir() / "processed_fusion_write.jsonl"


def get_trajectories_dir() -> Path:
    return get_rainevo_state_dir() / "trajectories"


def get_skill_suggestions_queue() -> Path:
    return get_rainevo_state_dir() / "skill_suggestions.jsonl"


def get_skill_card_state_path() -> Path:
    return get_rainevo_state_dir() / "skill_card_state.json"


def get_skill_archives_dir() -> Path:
    return get_rainevo_state_dir() / "skill_archives"


def get_dreams_dir() -> Path:
    return WORKSPACE / "memory" / ".dreams"


def ensure_rainevo_state_dir() -> Path:
    state_dir = get_rainevo_state_dir()
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir
