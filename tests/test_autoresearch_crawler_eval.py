from __future__ import annotations

from pathlib import Path

import scripts.autoresearch_crawler_eval as crawler_eval


def test_run_batch_eval_aggregates_by_source(tmp_path: Path, monkeypatch) -> None:
    run_dir = tmp_path / "run"
    sample_dir = run_dir / "samples"
    sample_dir.mkdir(parents=True)
    (sample_dir / "sample_1.json").write_text(
        '{"source":"eastmoney_news","title":"标题","content":"","category":""}',
        encoding="utf-8",
    )
    (sample_dir / "sample_2.json").write_text(
        '{"source":"zsxq","title":"标题","content":"正文内容","category":""}',
        encoding="utf-8",
    )

    def fake_single_eval(*, sample_path, candidate, backend, run_dir, index, tail_chars=2000):
        source = "eastmoney_news" if sample_path.name == "sample_1.json" else "zsxq"
        return {
            "elapsed_seconds": 2.0 if source == "eastmoney_news" else 4.0,
            "ok": True,
            "quality_score": 80.0 if source == "eastmoney_news" else 90.0,
            "sample_source": source,
            "sample_quality": "title_only" if source == "eastmoney_news" else "normal",
        }

    monkeypatch.setattr(crawler_eval, "run_single_eval", fake_single_eval)

    summaries = crawler_eval.run_batch_eval(
        candidates=[{"max_chars": 1600, "max_tokens": 300, "timeout": 75, "backend": "mlx"}],
        backend="mlx",
        sample_ids=[1, 2],
        task="test",
        run_dir=run_dir,
    )

    by_source = summaries[0]["by_source"]
    assert by_source["eastmoney_news"]["success_rate"] == 1.0
    assert by_source["eastmoney_news"]["title_only_runs"] == 1
    assert by_source["zsxq"]["median_quality_score"] == 90.0
