#!/usr/bin/env python3
"""
清理已完成的 subagent session（从 sessions.json 移除旧条目）。

修复点：
1. 不再把 .jsonl.lock 当作长期活跃标记；活跃判定改为“最近活动时间”模型：
   - 优先综合 sessions.json 的 updatedAt 与 transcript(jsonl) 文件 mtime
   - .jsonl.lock 仅作为一个“短期辅助信号”，不会单独长期保活
2. 写 sessions.json 时使用：官方同路径锁（sessions.json.lock）+ 版本快照校验 + 临时文件 + os.replace() 原子覆盖
3. 保留原有优点：
   - 只处理 agent:{agent_id}:subagent: 条目
   - 支持 --dry-run
   - 实际删除前会确认（可用 --yes 跳过）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

DEFAULT_AGENTS = ["xiangyu", "baiqi"]
DEFAULT_ACTIVE_IDLE_MINUTES = 30
DEFAULT_CLEANUP_AGE_HOURS = 2


@dataclass
class RemovalCandidate:
    key: str
    session_id: str
    last_activity_ts: float
    last_activity_source: str
    transcript_path: Optional[Path]
    lock_path: Optional[Path]


@dataclass
class CleanupPlan:
    agent_id: str
    store_path: Path
    removable: List[RemovalCandidate]
    skipped_unknown: List[str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="清理已完成的 subagent session（安全版：基于最近活动时间 + 原子写）。"
    )
    parser.add_argument(
        "--agents",
        nargs="+",
        default=DEFAULT_AGENTS,
        help=f"要处理的 agent 列表，默认: {' '.join(DEFAULT_AGENTS)}",
    )
    parser.add_argument(
        "--active-idle-minutes",
        type=int,
        default=DEFAULT_ACTIVE_IDLE_MINUTES,
        help=f"最近活动少于该分钟数视为仍可能活跃，默认 {DEFAULT_ACTIVE_IDLE_MINUTES}",
    )
    parser.add_argument(
        "--cleanup-age-hours",
        type=int,
        default=DEFAULT_CLEANUP_AGE_HOURS,
        help=f"最近活动超过该小时数才允许清理，默认 {DEFAULT_CLEANUP_AGE_HOURS}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅输出计划，不实际删除",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="跳过交互确认，直接执行",
    )
    return parser.parse_args()


def sessions_dir_for(agent_id: str) -> Path:
    return Path.home() / f".hermes/agents/{agent_id}/sessions"


def store_path_for(agent_id: str) -> Path:
    return sessions_dir_for(agent_id) / "sessions.json"


def parse_updated_at_seconds(value: object) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        ts_ms = float(value)
    except (TypeError, ValueError):
        return None
    if ts_ms <= 0:
        return None
    return ts_ms / 1000.0


def resolve_transcript_path(agent_id: str, entry: Dict[str, object]) -> Optional[Path]:
    session_dir = sessions_dir_for(agent_id)
    session_file = entry.get("sessionFile")
    if session_file:
        path = Path(str(session_file)).expanduser()
        if not path.is_absolute():
            path = session_dir / path
        return path

    session_id = entry.get("sessionId")
    if session_id:
        return session_dir / f"{session_id}.jsonl"
    return None


def resolve_lock_path(agent_id: str, entry: Dict[str, object]) -> Optional[Path]:
    session_id = entry.get("sessionId")
    if not session_id:
        return None
    return sessions_dir_for(agent_id) / f"{session_id}.jsonl.lock"


def safe_mtime(path: Optional[Path]) -> Optional[float]:
    if not path or not path.exists():
        return None
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def compute_last_activity(
    agent_id: str,
    entry: Dict[str, object],
) -> Tuple[Optional[float], Optional[str], Optional[Path], Optional[Path]]:
    """
    最近活动时间使用以下信号的最大值：
    - sessions.json 中的 updatedAt
    - transcript(.jsonl) 文件 mtime
    - .jsonl.lock 文件 mtime（仅作为短期辅助信号，不单独视为长期活跃）

    这样能避免：
    - 只靠 lock 文件，5 分钟/1 小时后误删
    - transcript 仍在写，但 sessions.json 的 updatedAt 未及时更新
    """
    transcript_path = resolve_transcript_path(agent_id, entry)
    lock_path = resolve_lock_path(agent_id, entry)

    candidates: List[Tuple[str, float]] = []

    updated_at = parse_updated_at_seconds(entry.get("updatedAt"))
    if updated_at is not None:
        candidates.append(("updatedAt", updated_at))

    transcript_mtime = safe_mtime(transcript_path)
    if transcript_mtime is not None:
        candidates.append(("transcript.mtime", transcript_mtime))

    lock_mtime = safe_mtime(lock_path)
    if lock_mtime is not None:
        candidates.append(("lock.mtime", lock_mtime))

    if not candidates:
        return None, None, transcript_path, lock_path

    source, ts = max(candidates, key=lambda item: item[1])
    return ts, source, transcript_path, lock_path


def is_target_subagent_key(agent_id: str, key: str) -> bool:
    return key.startswith(f"agent:{agent_id}:subagent:")


def load_json(path: Path) -> Dict[str, Dict[str, object]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} 内容不是 JSON object")
    return data


def plan_cleanup_for_data(
    agent_id: str,
    data: Dict[str, Dict[str, object]],
    now_ts: float,
    active_idle_seconds: int,
    cleanup_age_seconds: int,
) -> Tuple[List[RemovalCandidate], List[str]]:
    removable: List[RemovalCandidate] = []
    skipped_unknown: List[str] = []

    for key, entry in data.items():
        if not is_target_subagent_key(agent_id, key):
            continue
        if not isinstance(entry, dict):
            skipped_unknown.append(f"{key} (entry 不是 object)")
            continue

        session_id = str(entry.get("sessionId", ""))
        last_ts, source, transcript_path, lock_path = compute_last_activity(agent_id, entry)

        # 无法判断最近活动时，保守跳过，不做清理
        if last_ts is None or source is None:
            skipped_unknown.append(f"{key} (缺少 updatedAt / transcript / lock 活动信息)")
            continue

        age_seconds = now_ts - last_ts

        # 最近有活动：保留
        if age_seconds < active_idle_seconds:
            continue

        # 超过活跃空闲阈值，但还没到真正清理年龄：保留
        if age_seconds < cleanup_age_seconds:
            continue

        removable.append(
            RemovalCandidate(
                key=key,
                session_id=session_id,
                last_activity_ts=last_ts,
                last_activity_source=source,
                transcript_path=transcript_path,
                lock_path=lock_path,
            )
        )

    return removable, skipped_unknown


def plan_cleanup_for_agent(
    agent_id: str,
    active_idle_seconds: int,
    cleanup_age_seconds: int,
) -> CleanupPlan:
    store_path = store_path_for(agent_id)
    if not store_path.exists():
        return CleanupPlan(agent_id=agent_id, store_path=store_path, removable=[], skipped_unknown=[])

    data = load_json(store_path)
    removable, skipped_unknown = plan_cleanup_for_data(
        agent_id=agent_id,
        data=data,
        now_ts=time.time(),
        active_idle_seconds=active_idle_seconds,
        cleanup_age_seconds=cleanup_age_seconds,
    )
    return CleanupPlan(
        agent_id=agent_id,
        store_path=store_path,
        removable=removable,
        skipped_unknown=skipped_unknown,
    )


def format_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def format_age(age_seconds: float) -> str:
    minutes = int(age_seconds // 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def print_plan(plan: CleanupPlan, now_ts: float) -> None:
    if not plan.store_path.exists():
        print(f"[{plan.agent_id}] 未找到 {plan.store_path}，跳过")
        return

    print(f"\n[{plan.agent_id}] {plan.store_path}")

    if not plan.removable:
        print("  - 无可清理的旧 subagent session")
    else:
        print(f"  - 待清理 {len(plan.removable)} 个 subagent session:")
        for item in plan.removable:
            age = now_ts - item.last_activity_ts
            print(
                "    - "
                f"{item.key} | sessionId={item.session_id or '-'} | "
                f"last={format_ts(item.last_activity_ts)} ({format_age(age)} ago) | "
                f"source={item.last_activity_source}"
            )

    if plan.skipped_unknown:
        print(f"  - 保守跳过 {len(plan.skipped_unknown)} 个无法可靠判定的条目:")
        for msg in plan.skipped_unknown:
            print(f"    - {msg}")


def atomic_write_json(path: Path, data: Dict[str, Dict[str, object]]) -> None:
    """
    使用同目录临时文件 + os.replace() 原子替换。
    调用方需自行保证并发安全（当前由 sessions.json.lock + 版本校验负责）。
    """
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)

    fd, temp_path_str = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(parent),
        text=True,
    )
    temp_path = Path(temp_path_str)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())

        try:
            mode = path.stat().st_mode & 0o777
            os.chmod(temp_path, mode)
        except OSError:
            pass

        os.replace(temp_path, path)

        # 尽量把目录项也刷盘
        try:
            dir_fd = os.open(str(parent), os.O_DIRECTORY)
        except (AttributeError, OSError):
            dir_fd = None
        if dir_fd is not None:
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def apply_cleanup_for_agent(
    agent_id: str,
    planned_keys: Iterable[str],
    active_idle_seconds: int,
    cleanup_age_seconds: int,
) -> List[str]:
    """
    实际删除阶段（与 Hermes runtime 同锁域 + 乐观校验）：
    - 先读取当前 sessions.json，并记下 updatedAt 最大值作为版本快照
    - 基于这次读取重新计算当前仍可删除的 key，并与原计划求交集
    - 尝试独占创建官方同路径锁：sessions.json.lock；若被占用则直接放弃本次清理
    - 拿到锁后再次重读并比对快照；若期间有人更新过，则放弃本次清理
    - 快照未变时，再基于最新数据确认 key 仍满足条件，然后原子写回

    纯“重读-比对-写入”在第二次读取之后到 os.replace() 之前仍有竞态窗；
    这里改为与 Hermes 写入方共享同一把锁，避免覆盖并发更新。
    """
    store_path = store_path_for(agent_id)
    if not store_path.exists():
        return []

    planned_set = set(planned_keys)
    if not planned_set:
        return []

    def snapshot_max_updated_at(data: Dict[str, Dict[str, object]]) -> Optional[float]:
        max_updated_at: Optional[float] = None
        for entry in data.values():
            if not isinstance(entry, dict):
                continue
            updated_at = parse_updated_at_seconds(entry.get("updatedAt"))
            if updated_at is None:
                continue
            if max_updated_at is None or updated_at > max_updated_at:
                max_updated_at = updated_at
        return max_updated_at

    initial_data = load_json(store_path)
    initial_snapshot = snapshot_max_updated_at(initial_data)

    removable_now, _ = plan_cleanup_for_data(
        agent_id=agent_id,
        data=initial_data,
        now_ts=time.time(),
        active_idle_seconds=active_idle_seconds,
        cleanup_age_seconds=cleanup_age_seconds,
    )
    candidate_keys = planned_set & {item.key for item in removable_now}
    if not candidate_keys:
        return []

    lock_path = store_path.with_suffix(store_path.suffix + ".lock")
    lock_fd: Optional[int] = None
    created_lock = False
    try:
        try:
            lock_fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created_lock = True
        except FileExistsError:
            return []

        with os.fdopen(lock_fd, "w", encoding="utf-8") as lockf:
            lock_fd = None
            json.dump(
                {
                    "pid": os.getpid(),
                    "createdAt": datetime.now().isoformat(),
                },
                lockf,
                ensure_ascii=False,
                indent=2,
            )
            lockf.write("\n")
            lockf.flush()
            os.fsync(lockf.fileno())

        latest_data = load_json(store_path)
        latest_snapshot = snapshot_max_updated_at(latest_data)
        if latest_snapshot != initial_snapshot:
            return []

        removable_latest, _ = plan_cleanup_for_data(
            agent_id=agent_id,
            data=latest_data,
            now_ts=time.time(),
            active_idle_seconds=active_idle_seconds,
            cleanup_age_seconds=cleanup_age_seconds,
        )
        final_keys = sorted(candidate_keys & {item.key for item in removable_latest})
        if not final_keys:
            return []

        for key in final_keys:
            latest_data.pop(key, None)

        atomic_write_json(store_path, latest_data)
        return final_keys
    finally:
        if lock_fd is not None:
            try:
                os.close(lock_fd)
            except OSError:
                pass
        if created_lock:
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def confirm() -> bool:
    answer = input("\n确认执行删除？输入 'yes' 继续: ").strip().lower()
    return answer == "yes"


def main() -> int:
    args = parse_args()
    active_idle_seconds = max(args.active_idle_minutes, 1) * 60
    cleanup_age_seconds = max(args.cleanup_age_hours, 1) * 3600

    if cleanup_age_seconds <= active_idle_seconds:
        print(
            "错误：--cleanup-age-hours 必须大于 --active-idle-minutes，"
            "否则会导致刚过活跃阈值就被清理。",
            file=sys.stderr,
        )
        return 2

    plans = [
        plan_cleanup_for_agent(
            agent_id=agent_id,
            active_idle_seconds=active_idle_seconds,
            cleanup_age_seconds=cleanup_age_seconds,
        )
        for agent_id in args.agents
    ]

    now_ts = time.time()
    total_candidates = sum(len(plan.removable) for plan in plans)

    for plan in plans:
        print_plan(plan, now_ts)

    print(f"\n总计待清理: {total_candidates} 个 subagent session")

    if args.dry_run:
        print("当前为 --dry-run，仅展示计划；去掉 --dry-run 可实际执行。")
        return 0

    if total_candidates == 0:
        print("没有需要清理的条目。")
        return 0

    if not args.yes and not confirm():
        print("已取消。")
        return 1

    total_removed = 0
    for plan in plans:
        planned_keys = [item.key for item in plan.removable]
        removed = apply_cleanup_for_agent(
            agent_id=plan.agent_id,
            planned_keys=planned_keys,
            active_idle_seconds=active_idle_seconds,
            cleanup_age_seconds=cleanup_age_seconds,
        )
        if removed:
            print(f"[{plan.agent_id}] 已移除 {len(removed)} 个条目")
            total_removed += len(removed)
        else:
            print(f"[{plan.agent_id}] 无条目被实际删除（可能已被并发更新或不再满足条件）")

    print(f"\n清理完成，共移除 {total_removed} 个 subagent session。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
