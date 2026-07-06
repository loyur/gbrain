import json

from skills.rainevo.scripts import daily_info_append_raw as append_raw


def test_upsert_section_appends_then_replaces():
    section_1 = "\n".join(
        [
            append_raw.marker_start("2026-05-29", "midday"),
            "first",
            append_raw.marker_end("2026-05-29", "midday"),
        ]
    )
    section_2 = "\n".join(
        [
            append_raw.marker_start("2026-05-29", "midday"),
            "second",
            append_raw.marker_end("2026-05-29", "midday"),
        ]
    )

    content, action = append_raw.upsert_section("# Page\n", section_1, "2026-05-29", "midday")
    assert action == "appended"
    assert "first" in content

    content, action = append_raw.upsert_section(content, section_2, "2026-05-29", "midday")
    assert action == "replaced"
    assert "first" not in content
    assert "second" in content


def test_build_raw_section_keeps_part_text(tmp_path):
    day_dir = tmp_path / "2026-05-29"
    parts_dir = day_dir / "midday.parts"
    parts_dir.mkdir(parents=True)
    part = parts_dir / "part-001.md"
    part.write_text("### [1] 标题\n\n完整内容", encoding="utf-8")
    summary = {"start": "2026-05-29 00:00:00", "end": "2026-05-29 12:30:00", "row_count": 1}

    section = append_raw.build_raw_section("2026-05-29", "midday", summary, [part])

    assert append_raw.marker_start("2026-05-29", "midday") in section
    assert "完整内容" in section
    assert "part_count: 1" in section


def test_ensure_page_header_restores_missing_header():
    content = append_raw.ensure_page_header("<!-- marker -->\nbody\n", "2026-05-29")

    assert content.startswith("---\ntitle: 每日信息汇总 raw stage 2026-05-29")
    assert "# 每日信息汇总 2026-05-29" in content
    assert "<!-- marker -->" in content


def test_main_dry_run_does_not_write_stage_or_compiled(tmp_path, capsys, monkeypatch):
    state_root = tmp_path / "state"
    day_dir = state_root / "2026-05-29"
    parts_dir = day_dir / "midday.parts"
    parts_dir.mkdir(parents=True)
    (day_dir / "midday.summary.json").write_text(json.dumps({"row_count": 0}), encoding="utf-8")
    page_root = tmp_path / "pages"
    page_root.mkdir()
    page_path = page_root / "2026-05-29.md"
    page_path.write_text("# Page\n", encoding="utf-8")

    monkeypatch.setattr(
        "sys.argv",
        [
            "daily_info_append_raw.py",
            "--date",
            "2026-05-29",
            "--window",
            "midday",
            "--state-root",
            str(state_root),
            "--page-root",
            str(page_root),
            "--dry-run",
        ],
    )

    assert append_raw.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["dry_run"] is True
    assert output["raw_page_path"].endswith("state/2026-05-29/raw_page/daily_raw.md")
    assert not (state_root / "2026-05-29" / "raw_page" / "daily_raw.md").exists()
    assert page_path.read_text(encoding="utf-8") == "# Page\n"


def test_main_writes_stage_not_compiled(tmp_path, capsys, monkeypatch):
    state_root = tmp_path / "state"
    day_dir = state_root / "2026-05-29"
    parts_dir = day_dir / "midday.parts"
    parts_dir.mkdir(parents=True)
    (day_dir / "midday.summary.json").write_text(json.dumps({"row_count": 0}), encoding="utf-8")
    page_root = tmp_path / "compiled"
    page_root.mkdir()

    monkeypatch.setattr(
        "sys.argv",
        [
            "daily_info_append_raw.py",
            "--date",
            "2026-05-29",
            "--window",
            "midday",
            "--state-root",
            str(state_root),
            "--page-root",
            str(page_root),
        ],
    )

    assert append_raw.main() == 0
    output = json.loads(capsys.readouterr().out)
    raw_page = state_root / "2026-05-29" / "raw_page" / "daily_raw.md"
    assert output["raw_page_path"] == str(raw_page)
    assert raw_page.exists()
    assert append_raw.marker_start("2026-05-29", "midday") in raw_page.read_text(encoding="utf-8")
    assert not (page_root / "2026-05-29.md").exists()
