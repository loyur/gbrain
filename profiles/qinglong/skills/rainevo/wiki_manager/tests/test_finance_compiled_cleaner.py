from __future__ import annotations

from pathlib import Path

from skills.rainevo.wiki_manager.finance_compiled_cleaner import (
    StockIdentity,
    clean_stock_compiled_file,
    clean_stock_markdown,
    load_canonical_stock_registry,
)
from skills.rainevo.wiki_manager.renderer import dump_markdown


def _write_stock_page(root: Path, code: str, name: str, body: str = "# Page\n") -> Path:
    path = root / "个股分析" / f"{code}-{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        dump_markdown(
            {
                "title": f"{code}-{name}",
                "page_kind": "canonical_stock",
                "stock_code": code,
                "stock_name": name,
            },
            body,
        ),
        encoding="utf-8",
    )
    return path


def test_clean_stock_markdown_removes_other_stock_bullets_and_keeps_target() -> None:
    body = """# 002600.SZ-领益智造

## 关键信息

### 业务

- 领益智造：液冷和折叠屏业务推进，立敏达订单有望上修。
- 峰岹科技：电机控制芯片应用于机器人关节。
  延续说明也应随整条 bullet 删除。
- 德昌股份：家电电机与汽车 EPS 业务贡献增长。
- 行业背景：AI 服务器液冷链条需求提升。
"""
    result = clean_stock_markdown(
        body,
        stock_code="002600.SZ",
        stock_name="领益智造",
        registry=(
            StockIdentity("002600.SZ", "领益智造"),
            StockIdentity("688279.SH", "峰岹科技"),
            StockIdentity("605555.SH", "德昌股份"),
        ),
    )

    assert result.changed
    assert result.removed_bullets == 2
    assert "领益智造：液冷" in result.text
    assert "峰岹科技" not in result.text
    assert "延续说明也应随整条 bullet 删除" not in result.text
    assert "德昌股份" not in result.text
    assert "行业背景：AI 服务器液冷链条需求提升" in result.text


def test_clean_stock_markdown_leaves_unrelated_free_page_unchanged() -> None:
    body = """# 002600.SZ-领益智造

## 关键信息

- 领益智造：液冷订单持续兑现。
- 行业背景：AI 服务器价值量提升，英伟达客户需求和长盈精密对标均可作为分析背景。
"""
    result = clean_stock_markdown(
        body,
        stock_code="002600.SZ",
        stock_name="领益智造",
        registry=(
            StockIdentity("002600.SZ", "领益智造"),
            StockIdentity("688279.SH", "峰岹科技"),
            StockIdentity("300115.SZ", "长盈精密"),
            StockIdentity("NVDA.US", "英伟达"),
        ),
    )

    assert not result.changed
    assert result.text == body


def test_clean_stock_markdown_removes_prefixed_other_stock_subjects() -> None:
    body = """# 002600.SZ-领益智造

## 关键信息

- 1️⃣峰岹科技：主业受益于 AI 高增。
- （2）弹性标的：👉德昌股份、兆威机电。
- 领益智造：目标公司核心逻辑保留。
"""
    result = clean_stock_markdown(
        body,
        stock_code="002600.SZ",
        stock_name="领益智造",
        registry=(
            StockIdentity("002600.SZ", "领益智造"),
            StockIdentity("688279.SH", "峰岹科技"),
            StockIdentity("605555.SH", "德昌股份"),
        ),
    )

    assert result.removed_bullets == 2
    assert "峰岹科技" not in result.text
    assert "德昌股份" not in result.text
    assert "领益智造：目标公司核心逻辑保留" in result.text


def test_a_share_cleaning_does_not_treat_us_customer_as_offending_subject() -> None:
    body = """# 002600.SZ-领益智造

## 关键信息

- 英伟达客户需求推动领益智造液冷订单。
"""
    result = clean_stock_markdown(
        body,
        stock_code="002600.SZ",
        stock_name="领益智造",
        registry=(
            StockIdentity("002600.SZ", "领益智造"),
            StockIdentity("NVDA.US", "英伟达"),
        ),
    )

    assert not result.changed
    assert result.text == body


def test_load_registry_from_canonical_stock_pages(tmp_path: Path) -> None:
    compiled = tmp_path / "compiled"
    _write_stock_page(compiled, "002600.SZ", "领益智造")
    truncated = _write_stock_page(compiled, "688279.SH", "峰岹科技")
    truncated.write_text(
        dump_markdown(
            {
                "title": "688279.SH-峰岹科技",
                "page_kind": "canonical_stock",
                "stock_code": "688279.SH",
                "stock_name": "峰岹科",
            },
            "# Page\n",
        ),
        encoding="utf-8",
    )
    non_stock = compiled / "AI算力" / "液冷.md"
    non_stock.parent.mkdir(parents=True, exist_ok=True)
    non_stock.write_text(dump_markdown({"title": "液冷"}, "# 液冷\n"), encoding="utf-8")

    registry = load_canonical_stock_registry(compiled)

    assert StockIdentity("002600.SZ", "领益智造") in registry
    assert StockIdentity("688279.SH", "峰岹科技") in registry
    assert all(item.name != "液冷" for item in registry)


def test_clean_stock_compiled_file_uses_registry_and_writes_cleaned_page(tmp_path: Path) -> None:
    compiled = tmp_path / "compiled"
    target = _write_stock_page(
        compiled,
        "002600.SZ",
        "领益智造",
        """# 002600.SZ-领益智造

## 关键信息

- 领益智造：液冷链条兑现。
- 峰岹科技：机器人电机控制芯片。
- 德昌股份：汽车 EPS 进展。
""",
    )
    _write_stock_page(compiled, "688279.SH", "峰岹科技")
    _write_stock_page(compiled, "605555.SH", "德昌股份")

    result = clean_stock_compiled_file(target, compiled_root=compiled)

    cleaned = target.read_text(encoding="utf-8")
    assert result["changed"] is True
    assert result["removed_bullets"] == 2
    assert "领益智造：液冷链条兑现" in cleaned
    assert "峰岹科技" not in cleaned
    assert "德昌股份" not in cleaned
