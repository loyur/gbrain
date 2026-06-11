"""Unit tests for active_context.py — 规则晋升网关 & 会话级缓存."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from skills.rainevo.scripts.memory_consolidation.active_context import (
    ActiveContext,
    MIN_VERIFIED_SESSIONS,
    RECALL_HEAT_THRESHOLD,
    should_promote_to_memory,
)


ACTIVE_CONTEXT_MODULE = "skills.rainevo.scripts.memory_consolidation.active_context"


# ══════════════════════════════════════════════════════════
#  should_promote_to_memory — 热度阈值判断
# ══════════════════════════════════════════════════════════

class TestPromotionRecallHeat:
    """测试 recall_heat 阈值判断."""

    def test_heat_exactly_at_threshold_passes(self):
        """recall_heat == 0.8 且 session 数 >= 3 → 应晋升."""
        result = should_promote_to_memory(
            "fact-001",
            recall_heat=0.8,
            verified_sessions=["s1", "s2", "s3"],
        )
        assert result is True

    def test_heat_above_threshold_passes(self):
        """recall_heat > 0.8 且 session 数 >= 3 → 应晋升."""
        result = should_promote_to_memory(
            "fact-002",
            recall_heat=0.95,
            verified_sessions=["s1", "s2", "s3"],
        )
        assert result is True

    def test_heat_below_threshold_fails(self):
        """recall_heat < 0.8 → 即使 session 数充足也不晋升."""
        result = should_promote_to_memory(
            "fact-003",
            recall_heat=0.79,
            verified_sessions=["s1", "s2", "s3", "s4"],
        )
        assert result is False

    def test_heat_zero_fails(self):
        """recall_heat == 0 → 不晋升."""
        result = should_promote_to_memory(
            "fact-004",
            recall_heat=0.0,
            verified_sessions=["s1", "s2", "s3"],
        )
        assert result is False

    def test_heat_slightly_below_threshold_fails(self):
        """recall_heat == 0.799 → 不晋升."""
        result = should_promote_to_memory(
            "fact-005",
            recall_heat=RECALL_HEAT_THRESHOLD - 0.001,
            verified_sessions=["s1", "s2", "s3"],
        )
        assert result is False

    def test_metadata_override_heat_passes(self):
        """通过 _metadata_override 传入热量和 session."""
        result = should_promote_to_memory(
            "fact-006",
            _metadata_override={
                "recall_heat": 0.9,
                "verified_sessions": ["s1", "s2", "s3"],
            },
        )
        assert result is True

    def test_metadata_override_heat_fails(self):
        """通过 _metadata_override 传入低热量."""
        result = should_promote_to_memory(
            "fact-007",
            _metadata_override={
                "recall_heat": 0.3,
                "verified_sessions": ["s1", "s2", "s3"],
            },
        )
        assert result is False


# ══════════════════════════════════════════════════════════
#  should_promote_to_memory — 跨 session 稳定判断
# ══════════════════════════════════════════════════════════

class TestPromotionVerifiedSessions:
    """测试跨 session 稳定性判断."""

    def test_exactly_min_sessions_passes(self):
        """恰好 3 个不同 session 且 heat >= 0.8 → 晋升."""
        result = should_promote_to_memory(
            "fact-101",
            recall_heat=0.8,
            verified_sessions=["sess-a", "sess-b", "sess-c"],
        )
        assert result is True

    def test_more_than_min_sessions_passes(self):
        """5 个不同 session → 晋升."""
        result = should_promote_to_memory(
            "fact-102",
            recall_heat=0.9,
            verified_sessions=["s1", "s2", "s3", "s4", "s5"],
        )
        assert result is True

    def test_fewer_sessions_fails(self):
        """仅 2 个 session → 不晋升（即使 heat 足够）."""
        result = should_promote_to_memory(
            "fact-103",
            recall_heat=1.0,
            verified_sessions=["s1", "s2"],
        )
        assert result is False

    def test_single_session_fails(self):
        """仅 1 个 session → 不晋升."""
        result = should_promote_to_memory(
            "fact-104",
            recall_heat=0.9,
            verified_sessions=["s1"],
        )
        assert result is False

    def test_empty_sessions_fails(self):
        """空 session 列表 → 不晋升."""
        result = should_promote_to_memory(
            "fact-105",
            recall_heat=0.9,
            verified_sessions=[],
        )
        assert result is False

    def test_duplicate_sessions_dedup(self):
        """重复 session ID 应去重后再计数."""
        result = should_promote_to_memory(
            "fact-106",
            recall_heat=0.8,
            verified_sessions=["s1", "s1", "s1", "s2", "s2", "s3"],
        )
        # 去重后只有 s1, s2, s3 = 3 个 → 晋升
        assert result is True

    def test_duplicate_sessions_below_threshold(self):
        """重复 session 去重后不足 3 个 → 不晋升."""
        result = should_promote_to_memory(
            "fact-107",
            recall_heat=0.8,
            verified_sessions=["s1", "s1", "s2"],
        )
        # 去重后只有 s1, s2 = 2 个 → 不晋升
        assert result is False

    def test_both_conditions_must_hold(self):
        """热度够但 session 不够 → 不晋升."""
        assert should_promote_to_memory(
            "fact-108", recall_heat=0.9, verified_sessions=["s1", "s2"],
        ) is False

    def test_session_enough_heat_not_enough(self):
        """session 够但热度不够 → 不晋升."""
        assert should_promote_to_memory(
            "fact-109", recall_heat=0.5, verified_sessions=["s1", "s2", "s3"],
        ) is False


# ══════════════════════════════════════════════════════════
#  should_promote_to_memory — Rainevo metadata fallback（无数据时）
# ══════════════════════════════════════════════════════════

class TestPromotionNoMetadata:
    """当 Rainevo metadata 查询返回 None 时（无法获取元数据）."""

    @patch(f"{ACTIVE_CONTEXT_MODULE}._fetch_fact_metadata", return_value=None)
    @patch(f"{ACTIVE_CONTEXT_MODULE}._fetch_fact_metadata_from_rainevo", return_value=None)
    def test_no_metadata_returns_false(self, mock_rainevo, mock_default):
        """Rainevo metadata 无数据 → 不晋升."""
        result = should_promote_to_memory("nonexistent-fact")
        assert result is False


# ══════════════════════════════════════════════════════════
#  ActiveContext — push / get / drain
# ══════════════════════════════════════════════════════════

class TestActiveContextPushGet:
    """测试 push 和 get."""

    def test_push_single_item(self):
        ctx = ActiveContext(session_id="test-sess-1")
        ctx.push({"text": "第一条消息"})
        items = ctx.get()
        assert len(items) == 1
        assert items[0]["text"] == "第一条消息"
        assert items[0]["session_id"] == "test-sess-1"
        assert "captured_at" in items[0]

    def test_push_multiple_items(self):
        ctx = ActiveContext(session_id="test-sess-2")
        ctx.push({"text": "消息A"})
        ctx.push({"text": "消息B"})
        ctx.push({"text": "消息C"})
        items = ctx.get()
        assert len(items) == 3
        assert [i["text"] for i in items] == ["消息A", "消息B", "消息C"]

    def test_push_preserves_existing_fields(self):
        ctx = ActiveContext(session_id="test-sess-3")
        ctx.push({"text": "消息", "extra_key": "extra_value"})
        items = ctx.get()
        assert items[0]["extra_key"] == "extra_value"

    def test_get_returns_copy(self):
        """get() 返回副本，修改不影响缓存."""
        ctx = ActiveContext(session_id="test-sess-4")
        ctx.push({"text": "原始"})
        items = ctx.get()
        items[0]["text"] = "已修改"
        assert ctx.get()[0]["text"] == "原始"

    def test_empty_context(self):
        ctx = ActiveContext(session_id="test-sess-5")
        assert ctx.get() == []


# ══════════════════════════════════════════════════════════
#  ActiveContext — drain_to_fusion
# ══════════════════════════════════════════════════════════

class TestActiveContextDrain:
    """测试 drain_to_fusion：连续 push 只有 drain 才写入队列."""

    def test_drain_writes_all_pushed_items(self):
        """3 条 push → drain 写入 3 条."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(
                session_id="drain-test-1",
                pending_path=tmp_path,
            )
            ctx.push({"text": "结论1"})
            ctx.push({"text": "结论2"})
            ctx.push({"text": "结论3"})

            # drain 前文件应为空或不存在
            assert tmp_path.stat().st_size == 0 if tmp_path.exists() else True

            count = ctx.drain_to_fusion()
            assert count == 3

            # 验证文件内容
            lines = tmp_path.read_text(encoding="utf-8").strip().split("\n")
            assert len(lines) == 3
            texts = [json.loads(line)["text"] for line in lines]
            assert texts == ["结论1", "结论2", "结论3"]

            # drain 后缓存应清空
            assert ctx.get() == []
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_drain_empty_buffer_returns_zero(self):
        """空缓存 drain 返回 0."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="drain-test-2", pending_path=tmp_path)
            count = ctx.drain_to_fusion()
            assert count == 0
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_drain_clears_buffer(self):
        """drain 后再 get 应为空."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="drain-test-3", pending_path=tmp_path)
            ctx.push({"text": "A"})
            ctx.push({"text": "B"})

            assert len(ctx.get()) == 2
            ctx.drain_to_fusion()
            assert ctx.get() == []
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_second_drain_returns_zero(self):
        """第一次 drain 清空后，第二次 drain 返回 0."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="drain-test-4", pending_path=tmp_path)
            ctx.push({"text": "X"})
            assert ctx.drain_to_fusion() == 1
            assert ctx.drain_to_fusion() == 0
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_drain_dry_run_does_not_write(self):
        """dry_run=True 不写文件，但清空缓存并返回数量."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="drain-test-5", pending_path=tmp_path)
            ctx.push({"text": "dry1"})
            ctx.push({"text": "dry2"})

            count = ctx.drain_to_fusion(dry_run=True)
            assert count == 2
            assert not tmp_path.exists() or tmp_path.stat().st_size == 0
            assert ctx.get() == []
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_push_after_drain_accumulates_newly(self):
        """drain 后再 push 新条目，新 drain 只写新条目."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="drain-test-6", pending_path=tmp_path)
            ctx.push({"text": "old"})
            ctx.drain_to_fusion()

            ctx.push({"text": "new1"})
            ctx.push({"text": "new2"})

            count = ctx.drain_to_fusion()
            assert count == 2

            lines = tmp_path.read_text(encoding="utf-8").strip().split("\n")
            assert len(lines) == 3  # 1 old + 2 new
            assert json.loads(lines[-1])["text"] == "new2"
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_session_id_injected(self):
        """drain 写入的每条记录都包含 session_id."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".jsonl", delete=False, prefix="pending_"
        ) as f:
            tmp_path = Path(f.name)

        try:
            ctx = ActiveContext(session_id="my-session-xyz", pending_path=tmp_path)
            ctx.push({"text": "测试"})
            ctx.drain_to_fusion()

            line = tmp_path.read_text(encoding="utf-8").strip()
            record = json.loads(line)
            assert record["session_id"] == "my-session-xyz"
        finally:
            tmp_path.unlink(missing_ok=True)
