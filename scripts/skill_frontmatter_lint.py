#!/usr/bin/env python3
"""
skill_frontmatter_lint.py — Skill frontmatter 接口声明校验器（方案 A 核心实现）

功能：
  1. 扫描 skills/ 下所有 SKILL.md（含 .disabled/），解析 frontmatter
  2. 检查 requires/ensures 字段格式是否合法
  3. 检查 cross-reference 合法性（referenced skill 必须实际存在）
  4. 输出报告：WARN（缺少字段） / ERROR（格式非法 / reference 断裂） / OK

使用方式：
    # 校验全部 skill
    python3 scripts/skill_frontmatter_lint.py

    # 校验单个 skill
    python3 scripts/skill_frontmatter_lint.py --skill rainevo

    # 输出 JSON 格式报告
    python3 scripts/skill_frontmatter_lint.py --json

    # 同时检查 cross-reference 断裂
    python3 scripts/skill_frontmatter_lint.py --check-refs
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any


# ─── 常量 ──────────────────────────────────────────────────────────────────────

HERMES_HOME = Path.home() / ".hermes"
SKILLS_DIR = HERMES_HOME / "skills"

# 合法的 requires 类型前缀
VALID_REQUIRES_TYPES = {
    "skill", "module", "env", "tool", "service", "file", "table", "command",
}

# 合法的 ensures 类型前缀
VALID_ENSURES_TYPES = {
    "output", "state", "side-effect", "data", "report", "wiki",
    "database", "memory",
}

ALL_VALID_TYPES = VALID_REQUIRES_TYPES | VALID_ENSURES_TYPES

# 允许的值校验（简易正则）
REQUIRES_PATTERN = re.compile(r"^(skill|module|env|tool|service|file|table|command):.+")
ENSURES_PATTERN = re.compile(r"^(output|state|side-effect|data|report|wiki|database|memory):.+")


# ─── 核心函数 ──────────────────────────────────────────────────────────────────

def parse_frontmatter(content: str) -> dict[str, Any] | None:
    """简易 YAML frontmatter 解析（只提取需要字段，不依赖 yaml 库）"""
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        return None

    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break

    if end_idx == -1:
        return None

    result: dict[str, Any] = {}
    in_list_key = None
    list_values: list[str] = []

    for line in lines[1:end_idx]:
        stripped = line.strip()

        # 判断是否在列表延续中
        if stripped.startswith("- "):
            if in_list_key is not None:
                val = stripped[2:].strip()
                # Strip surrounding quotes from list items
                if (val.startswith('"') and val.endswith('"')) or \
                   (val.startswith("'") and val.endswith("'")):
                    val = val[1:-1]
                list_values.append(val)
            continue
        else:
            # 结束上一个列表
            if in_list_key is not None and list_values:
                result[in_list_key] = list_values
                list_values = []
            in_list_key = None

        if ":" not in stripped:
            continue

        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()

        if value == "" or value == ">" or value == "|-":
            # 后续可能是列表或多行
            if key:
                in_list_key = key
                list_values = []
        elif value:
            # Strip surrounding quotes (single or double) from scalar values
            if (value.startswith('"') and value.endswith('"')) or \
               (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            result[key] = value

    # 收尾最后一个列表
    if in_list_key is not None and list_values:
        result[in_list_key] = list_values

    return result


def validate_item(item: str, valid_prefixes: set[str], context: str) -> list[str]:
    """验证单个 requires/ensures 条目"""
    errors = []
    if ":" not in item:
        errors.append(f"格式错误（缺少 ':' 分隔符）：'{item}'（{context}）")
        return errors

    prefix, _, value = item.partition(":")
    prefix = prefix.strip()
    value = value.strip()

    if not value:
        errors.append(f"值为空：'{item}'（{context}）")
    if prefix not in valid_prefixes:
        types_str = ", ".join(sorted(valid_prefixes))
        errors.append(
            f"非法类型前缀 '{prefix}'：'{item}'（{context}，合法类型：{types_str}）"
        )

    return errors


def validate_skill_contracts(
    skill_path: Path,
    frontmatter: dict[str, Any],
    check_refs: bool = False,
    all_skill_names: set[str] | None = None,
) -> dict[str, Any]:
    """验证单个 skill 的 requires/ensures 字段"""
    name = frontmatter.get("name", skill_path.parent.name)
    result = {
        "skill": name,
        "path": str(skill_path),
        "status": "OK",
        "requires_errors": [],
        "ensures_errors": [],
        "warnings": [],
        "has_contracts": False,
    }

    requires = frontmatter.get("requires")
    ensures = frontmatter.get("ensures")

    # 检查是否缺少字段
    if requires is None and ensures is None:
        result["status"] = "WARN"
        result["warnings"].append("缺少 requires 和 ensures 字段（建议补充）")
        return result

    result["has_contracts"] = True

    # 校验 requires
    if requires is not None:
        if not isinstance(requires, list):
            result["requires_errors"].append(f"requires 应为数组，实际类型为 {type(requires).__name__}")
        else:
            for item in requires:
                if not isinstance(item, str):
                    result["requires_errors"].append(f"requires 条目应为字符串，实际为 {type(item).__name__}: {item}")
                    continue
                result["requires_errors"].extend(validate_item(item, VALID_REQUIRES_TYPES, f"requires of {name}"))

                # cross-reference 检查
                if check_refs and all_skill_names is not None and item.startswith("skill:"):
                    ref_name = item.split(":", 1)[1].strip()
                    if ref_name and ref_name not in all_skill_names:
                        result["requires_errors"].append(
                            f"cross-reference 断裂：requires 中引用了 skill '{ref_name}'，但该 skill 不存在"
                        )

    # 校验 ensures
    if ensures is not None:
        if not isinstance(ensures, list):
            result["ensures_errors"].append(f"ensures 应为数组，实际类型为 {type(ensures).__name__}")
        else:
            for item in ensures:
                if not isinstance(item, str):
                    result["ensures_errors"].append(f"ensures 条目应为字符串，实际为 {type(item).__name__}: {item}")
                    continue
                result["ensures_errors"].extend(validate_item(item, VALID_ENSURES_TYPES, f"ensures of {name}"))

    # 确定最终状态
    total_errors = len(result["requires_errors"]) + len(result["ensures_errors"])
    if total_errors > 0:
        result["status"] = "ERROR"
    elif result["warnings"]:
        result["status"] = "WARN"
    else:
        result["status"] = "OK"

    return result


def scan_all_skills() -> dict[str, dict[str, Any]]:
    """扫描所有 SKILL.md（含 disabled 目录）"""
    results = {}

    # 收集所有 skill 目录
    all_skills = list(SKILLS_DIR.rglob("SKILL.md"))
    # 也包括 .disabled 下的
    disabled_dir = SKILLS_DIR / ".disabled"
    if disabled_dir.exists():
        all_skills.extend(disabled_dir.rglob("SKILL.md"))

    for skill_md in sorted(all_skills):
        try:
            content = skill_md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        fm = parse_frontmatter(content)
        if fm is None:
            results[str(skill_md)] = {
                "skill": skill_md.parent.name,
                "path": str(skill_md),
                "status": "ERROR",
                "error": "无法解析 YAML frontmatter",
            }
            continue

        name = fm.get("name", skill_md.parent.name)
        results[name] = {
            "skill_md_path": str(skill_md),
            "frontmatter": fm,
        }

    return results


def cmd_lint(args: argparse.Namespace) -> int:
    """lint 命令入口"""
    all_skills_data = scan_all_skills()

    # 收集所有 skill name 用于 cross-reference 检查
    all_skill_names = set(all_skills_data.keys())

    if args.skill:
        # 单 skill 检查
        skill_name = args.skill
        if skill_name not in all_skills_data:
            # 尝试通过 path 匹配
            matched = None
            for name, data in all_skills_data.items():
                if skill_name in data.get("skill_md_path", ""):
                    matched = (name, data)
                    break
            if not matched:
                print(f"未找到 skill: {skill_name}")
                return 1
            skill_name, data = matched
        else:
            data = all_skills_data[skill_name]

        fm = data.get("frontmatter")
        if fm is None:
            print(f"SkiLL {skill_name}: frontmatter 解析失败")
            return 1

        result = validate_skill_contracts(
            Path(data["skill_md_path"]), fm,
            check_refs=args.check_refs,
            all_skill_names=all_skill_names,
        )
        _print_result(result, args.json)
        return 0 if result["status"] != "ERROR" else 1

    # 全部 skill 扫描
    errors = 0
    warnings = 0
    ok_count = 0
    results = []

    for skill_file in sorted({
        Path(d["skill_md_path"]) for d in all_skills_data.values()
        if "skill_md_path" in d
    }):
        content = skill_file.read_text(encoding="utf-8")
        fm = parse_frontmatter(content)
        if fm is None:
            print(f"  [ERROR] {skill_file}: frontmatter 解析失败")
            errors += 1
            continue

        result = validate_skill_contracts(
            skill_file, fm,
            check_refs=args.check_refs,
            all_skill_names=all_skill_names,
        )
        results.append(result)

        if result["status"] == "ERROR":
            errors += 1
        elif result["status"] == "WARN":
            warnings += 1
        else:
            ok_count += 1

        if args.json:
            continue

        _print_result(result, json_mode=False, prefix="  ")

    # 汇总
    if args.json:
        import json as _json
        print(_json.dumps({
            "total": len(results),
            "ok": ok_count,
            "warn": warnings,
            "errors": errors,
            "results": results,
        }, indent=2, ensure_ascii=False))
    else:
        print(f"\n{'='*60}")
        print(f"汇总：{len(results)} total | ✅ {ok_count} OK | ⚠️  {warnings} WARN | ❌ {errors} ERROR")

    return 1 if errors > 0 else 0


def _print_result(result: dict[str, Any], json_mode: bool = False, prefix: str = "") -> None:
    if json_mode:
        import json as _json
        print(_json.dumps(result, indent=2, ensure_ascii=False))
        return

    status_icon = {"OK": "✅", "WARN": "⚠️ ", "ERROR": "❌"}.get(result["status"], "❓")
    print(f"{prefix}{status_icon} [{result['status']}] {result['skill']}")

    for warn in result.get("warnings", []):
        print(f"{prefix}  ⚠️  {warn}")
    for err in result.get("requires_errors", []):
        print(f"{prefix}  ❌ [requires] {err}")
    for err in result.get("ensures_errors", []):
        print(f"{prefix}  ❌ [ensures] {err}")


def cmd_status_report(args: argparse.Namespace) -> int:
    """输出全局状态摘要（用于 skill_index_collector 集成）"""
    all_skills_data = scan_all_skills()
    all_skill_names = set(all_skills_data.keys())

    has_contracts = 0
    missing_contracts = 0
    invalid = 0

    for name, data in all_skills_data.items():
        fm = data.get("frontmatter")
        if fm is None:
            continue

        if "requires" in fm or "ensures" in fm:
            result = validate_skill_contracts(
                Path(data.get("skill_md_path", "")), fm,
                check_refs=False, all_skill_names=all_skill_names,
            )
            if result["status"] == "ERROR":
                invalid += 1
            else:
                has_contracts += 1
        else:
            missing_contracts += 1

    print(f"skills_with_contracts: {has_contracts}")
    print(f"skills_missing_contracts: {missing_contracts}")
    print(f"skills_invalid_contracts: {invalid}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Skill frontmatter 接口声明校验器",
    )
    parser.add_argument("--skill", help="只校验指定 skill（name 或 path 片段）")
    parser.add_argument("--check-refs", action="store_true", help="检查 cross-reference 断裂")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式报告")
    parser.add_argument(
        "command", nargs="?",
        choices=["lint", "status"],
        default="lint",
        help="lint（默认，校验）| status（统计报告）",
    )

    args = parser.parse_args()
    if args.command == "status":
        return cmd_status_report(args)
    return cmd_lint(args)


if __name__ == "__main__":
    sys.exit(main())
