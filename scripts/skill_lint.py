#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
skill_lint.py — SKILL.md 门禁检查脚本
检查目标：行数 / token 估算 / description / 敏感词 / references / 代码块 / changelog 污染

用法:
    python skill_lint.py check <skill_path>          # 检查单个文件
    python skill_lint.py check <skill_dir>           # 检查目录下所有 SKILL.md
    python skill_lint.py check /path/to/skill1 /path/to/skill2  # 多个目标
    python skill_lint.py check . --json              # 当前目录递归检查，JSON 输出
    python skill_lint.py check . --report            # 人类可读格式（默认）
    python skill_lint.py check . --strict            # 所有 warn 视为 fail
    python skill_lint.py check . --allow-127          # 不报 127.0.0.1 敏感词（供内部技能用）

阈值均可通过环境变量或 --config 覆盖：
    SKILL_LINT_MAX_LINES=500
    SKILL_LINT_MAX_TOKENS=5000
    SKILL_LINT_MAX_DESC_LEN=300
    SKILL_LINT_MAX_CODE_LINES=20
"""

import argparse
import json
import os
import re
import sys
import textwrap
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional

# ── 阈值配置 ──────────────────────────────────────────────────────────────

DEFAULT_MAX_LINES = 500
DEFAULT_MAX_TOKENS = 5000
DEFAULT_MAX_DESC_LEN = 300       # description 字段最大字符数
DEFAULT_MAX_CODE_LINES = 20      # 代码块超此行数则警告

# 敏感词（英文 KEYS，report 仅标记行号）
ENGLISH_SENSITIVE_KEYS = [
    re.compile(r'\bapi[_-]?key\b', re.IGNORECASE),
    re.compile(r'\bsecret\b', re.IGNORECASE),
    re.compile(r'\btoken\b(?!\s*/)', re.IGNORECASE),   # 排除 "token/" 类路径
    re.compile(r'\bpassword\b', re.IGNORECASE),
    re.compile(r'\bsecret[_-]?key\b', re.IGNORECASE),
    re.compile(r'\baccess[_-]?key\b', re.IGNORECASE),
]
# 敏感词（中文 KEYS）
CHINESE_SENSITIVE_KEYS = [
    '账户', '账号', '密码', '密钥', '私钥', 'api密钥',
]
# 网络地址敏感词
NETWORK_SENSITIVE_PATTERNS = [
    re.compile(r'https?://[^\s:]+:\d+'),            # http://host:port / https://host:port
    re.compile(r'127\.0\.0\.1:\d+'),                # 127.0.0.1:N
    re.compile(r'localhost:\d+'),                   # localhost:N
]

# Changelog 污染关键词（出现在前 30 行则判定为污染）
CHANGELOG_LEAD_INDICATORS = [
    re.compile(r'^#{1,3}\s*changelog', re.IGNORECASE),
    re.compile(r'^#{1,3}\s*更新日志', re.IGNORECASE),
    re.compile(r'^#{1,3}\s*版本历史', re.IGNORECASE),
    re.compile(r'^#{1,3}\s*change\s*log', re.IGNORECASE),
    re.compile(r'^#{1,3}\s*更新记录', re.IGNORECASE),
]

# References / index 缺失检查：description 中应包含对 references/ 或 modules/ 的说明
REFERENCED_SUBDIRS = ['references', 'modules', 'scripts', 'docs']

AUTO_EVOLUTION_REQUIRED_PHRASES = [
    "Every research or optimization run must write one AI wiki experience record",
    "one run-level record",
    "All wiki, knowledge base, memory, and runtime record files are no-git records",
    "Only code changes and core Markdown changes enter the outer source git path",
    "CODEX_REVIEW_PATHS",
    "CODEX_REVIEW_AUTO_COMMIT_PATHS",
    "Do not create one wiki entry per round",
]

AUTO_EVOLUTION_WIKI_PATH_MARKERS = [
    "skills/rainevo/memory/macwiki/",
    "memory/macwiki",
    "ai/compiled/",
]

AUTO_EVOLUTION_LEGACY_GATE_SCRIPTS = [
    "scripts/codex_review_gate.sh",
    "scripts/opencode_review_gate.sh",
]

AUTO_EVOLUTION_NEGATION_MARKERS = [
    "do not",
    "don't",
    "instead of",
    "not ",
    "no ",
    "no-git",
    "no git",
    "禁止",
    "不要",
    "不得",
    "不是",
]

# ── 数据模型 ──────────────────────────────────────────────────────────────

@dataclass
class LintIssue:
    code: str          # e.g. "TOO_MANY_LINES"
    severity: str      # "error" | "warn" | "info"
    message: str
    line: Optional[int] = None
    snippet: Optional[str] = None

    def dict(self):
        d = asdict(self)
        return {k: v for k, v in d.items() if v is not None}

@dataclass
class LintResult:
    path: str
    passed: bool
    error_count: int = 0
    warn_count: int = 0
    info_count: int = 0
    issues: List[LintIssue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def add(self, issue: LintIssue):
        self.issues.append(issue)
        if issue.severity == "error":
            self.error_count += 1
        elif issue.severity == "warn":
            self.warn_count += 1
        else:
            self.info_count += 1

    def dict(self):
        return {
            "path": self.path,
            "passed": self.passed,
            "error_count": self.error_count,
            "warn_count": self.warn_count,
            "info_count": self.info_count,
            "issues": [i.dict() for i in self.issues],
            "stats": self.stats,
        }

# ── 核心检查逻辑 ─────────────────────────────────────────────────────────

def estimate_tokens(content: str) -> int:
    """粗估 token 数：中文按 2 char ≈ 1 token，英文按 4 char ≈ 1 token"""
    chinese = sum(1 for c in content if '\u4e00' <= c <= '\u9fff')
    non_chinese = len(content) - chinese
    return int(chinese * 0.5) + int(non_chinese * 0.25)

def find_code_blocks(lines: List[str]):
    """返回 [(start_line, end_line, lang, line_count), ...]"""
    blocks = []
    in_block = False
    start_line = 0
    lang = ""
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            if not in_block:
                in_block = True
                start_line = i
                lang = line.strip()[3:].strip()
            else:
                blocks.append((start_line + 1, i + 1, lang, i - start_line))
                in_block = False
    return blocks

def check_sensitive_words(content: str, lines: List[str], allow_127: bool) -> List[LintIssue]:
    """检查敏感词，返回 issues 列表"""
    issues = []
    content_lower = content.lower()

    for pat in ENGLISH_SENSITIVE_KEYS:
        for m in pat.finditer(content):
            # 找所在行
            line_num = content[:m.start()].count('\n') + 1
            line_text = lines[line_num - 1] if line_num <= len(lines) else ""
            # 过滤掉注释中的 api_key 示例
            stripped = line_text.strip()
            if stripped.startswith('#') or stripped.startswith('//'):
                continue
            issues.append(LintIssue(
                code="SENSITIVE_KEYWORD",
                severity="error",
                message=f"发现敏感词 '{m.group()}'，可能泄露凭证",
                line=line_num,
                snippet=line_text.strip()[:120],
            ))

    for kw in CHINESE_SENSITIVE_KEYS:
        idx = 0
        while idx < len(content):
            pos = content.find(kw, idx)
            if pos == -1:
                break
            line_num = content[:pos].count('\n') + 1
            line_text = lines[line_num - 1] if line_num <= len(lines) else ""
            stripped = line_text.strip()
            if stripped.startswith('#') or stripped.startswith('//'):
                idx = pos + 1
                continue
            issues.append(LintIssue(
                code="SENSITIVE_KEYWORD_CN",
                severity="error",
                message=f"发现中文敏感词 '{kw}'，可能泄露凭证",
                line=line_num,
                snippet=line_text.strip()[:120],
            ))
            idx = pos + 1

    for pat in NETWORK_SENSITIVE_PATTERNS:
        for m in pat.finditer(content):
            if allow_127 and '127.0.0.1' in m.group():
                continue
            line_num = content[:m.start()].count('\n') + 1
            line_text = lines[line_num - 1] if line_num <= len(lines) else ""
            issues.append(LintIssue(
                code="SENSITIVE_NETWORK",
                severity="warn",
                message=f"发现内网/端口地址 '{m.group()}'，如为真实地址则为高风险",
                line=line_num,
                snippet=line_text.strip()[:120],
            ))
    return issues

def extract_frontmatter(content: str) -> tuple[dict, str]:
    """提取 YAML frontmatter（如果存在），返回 (fm_dict, body)"""
    fm = {}
    body = content
    if content.startswith('---'):
        end = content.find('\n---', 4)
        if end != -1:
            fm_text = content[4:end]
            body = content[end + 4:].lstrip('\n')
            # 简单解析 YAML frontmatter
            for line in fm_text.splitlines():
                if ':' in line:
                    key, val = line.split(':', 1)
                    fm[key.strip()] = val.strip().strip('"').strip("'")
    return fm, body

def extract_description_from_body(body: str) -> str:
    """从 body 中提取第一个 description（第一个 ## 之前的段落）"""
    lines = body.splitlines()
    desc_lines = []
    for line in lines:
        if line.startswith('## ') or line.startswith('# '):
            break
        desc_lines.append(line)
    return '\n'.join(desc_lines).strip()

def is_auto_evolution_skill(path: str, fm: dict) -> bool:
    """Return True for the auto-evolution contract skill only."""
    normalized = str(path).replace("\\", "/")
    return normalized.endswith("skills/local-imports/auto-evolution/SKILL.md") or fm.get("name") == "auto-evolution"

def has_negation_marker(text: str) -> bool:
    lower = text.lower()
    return any(marker in lower for marker in AUTO_EVOLUTION_NEGATION_MARKERS)

def check_auto_evolution_contract(content: str, lines: List[str]) -> List[LintIssue]:
    """Auto-evolution has workflow-critical rules that should be machine-checkable."""
    issues: List[LintIssue] = []

    for phrase in AUTO_EVOLUTION_REQUIRED_PHRASES:
        if phrase not in content:
            issues.append(LintIssue(
                code="AUTO_EVOLUTION_MISSING_CONTRACT",
                severity="error",
                message=f"auto-evolution 缺少必需契约片段: {phrase}",
            ))

    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        lower = stripped.lower()

        for script in AUTO_EVOLUTION_LEGACY_GATE_SCRIPTS:
            if script in stripped and not has_negation_marker(stripped):
                issues.append(LintIssue(
                    code="AUTO_EVOLUTION_LEGACY_GATE",
                    severity="error",
                    message=f"auto-evolution 不得直接调用旧 review gate: {script}",
                    line=i,
                    snippet=stripped[:120],
                ))

        if "CODEX_REVIEW_AUTO_COMMIT_PATHS" in stripped or "CODEX_REVIEW_PATHS" in stripped:
            if any(marker in stripped for marker in AUTO_EVOLUTION_WIKI_PATH_MARKERS):
                issues.append(LintIssue(
                    code="AUTO_EVOLUTION_WIKI_IN_GATE_PATHS",
                    severity="error",
                    message="auto-evolution 的 source gate path env 不得包含 wiki/memory/runtime 路径",
                    line=i,
                    snippet=stripped[:120],
                ))

        wiki_git_markers = (
            "wiki evidence commit",
            "wiki git commit",
            "nested wiki review gate",
            "macclaw git evidence",
            "macclaw git commit",
        )
        if any(marker in lower for marker in wiki_git_markers) and not has_negation_marker(stripped):
            issues.append(LintIssue(
                code="AUTO_EVOLUTION_WIKI_GIT",
                severity="error",
                message="auto-evolution wiki 记录是 no-git 经验记录，不得要求 wiki git/evidence/review gate",
                line=i,
                snippet=stripped[:120],
            ))

        per_round_markers = (
            "one wiki entry per round",
            "per-round wiki entry",
            "per-round wiki entries",
            "每轮 wiki",
            "逐轮 wiki",
        )
        if any(marker in lower for marker in per_round_markers) and not has_negation_marker(stripped):
            issues.append(LintIssue(
                code="AUTO_EVOLUTION_PER_ROUND_WIKI",
                severity="error",
                message="auto-evolution 应保持 run-level AI wiki 记录，不得恢复逐轮 wiki entry",
                line=i,
                snippet=stripped[:120],
            ))

    return issues

def lint_skill(content: str, path: str, opts) -> LintResult:
    """对单个 SKILL.md 执行所有检查"""
    result = LintResult(path=path, passed=True)
    lines = content.splitlines()
    n_lines = len(lines)

    # ── 统计信息 ────────────────────────────────────────────
    n_tokens = estimate_tokens(content)
    code_blocks = find_code_blocks(lines)
    fm, body = extract_frontmatter(content)

    result.stats = {
        "lines": n_lines,
        "tokens_estimated": n_tokens,
        "code_blocks": len(code_blocks),
        "has_frontmatter": bool(fm),
        "frontmatter_keys": list(fm.keys()),
    }

    # ── 1. 行数检查 ──────────────────────────────────────────
    if n_lines > opts.max_lines:
        result.add(LintIssue(
            code="TOO_MANY_LINES",
            severity="error",
            message=f"行数 {n_lines} 超过上限 {opts.max_lines}",
        ))

    # ── 2. Token 估算 ───────────────────────────────────────
    if n_tokens > opts.max_tokens:
        result.add(LintIssue(
            code="TOO_MANY_TOKENS",
            severity="warn",
            message=f"估算 token 数 {n_tokens} 超过上限 {opts.max_tokens}（如需精确值请用 tiktoken）",
        ))

    # ── 3. description 检查 ─────────────────────────────────
    desc_in_fm = fm.get('description', '')
    desc_in_body = extract_description_from_body(body)

    if not desc_in_fm and not desc_in_body:
        result.add(LintIssue(
            code="MISSING_DESCRIPTION",
            severity="error",
            message="description 字段为空或缺失",
        ))
    elif desc_in_fm and len(desc_in_fm) > opts.max_desc_len:
        result.add(LintIssue(
            code="DESCRIPTION_TOO_LONG",
            severity="warn",
            message=f"description 长度 {len(desc_in_fm)} 超过上限 {opts.max_desc_len}",
        ))

    # ── 4. 敏感词检查 ───────────────────────────────────────
    sensitive_issues = check_sensitive_words(content, lines, opts.allow_127)
    for issue in sensitive_issues:
        result.add(issue)

    # ── 5. references/ 索引检查 ──────────────────────────────
    skill_dir = Path(path).parent
    has_subdirs = []
    missing_refs_notice = []
    for subdir in REFERENCED_SUBDIRS:
        subdir_path = skill_dir / subdir
        if subdir_path.exists() and subdir_path.is_dir():
            has_subdirs.append(subdir)
            # references/ 和 modules/ 应在 description 或正文中被提及
            if subdir in ('references', 'modules'):
                if subdir not in content:
                    missing_refs_notice.append(subdir)

    if missing_refs_notice and opts.strict:
        for subdir in missing_refs_notice:
            result.add(LintIssue(
                code="UNINDEXED_SUBDIR",
                severity="warn",
                message=f"存在 {subdir}/ 目录但 description 未索引，可能导致 AI 无法发现",
            ))

    # ── 6. 超长代码块检查 ───────────────────────────────────
    for start, end, lang, count in code_blocks:
        if count > opts.max_code_lines:
            snippet = '\n'.join(lines[start - 1:min(start + 2, end - 1)])
            result.add(LintIssue(
                code="LONG_CODE_BLOCK",
                severity="warn",
                message=f"代码块行数 {count} 超过上限 {opts.max_code_lines}（行 {start}–{end}，语言: {lang or 'text'}）",
                line=start,
                snippet=snippet[:120],
            ))

    # ── 7. Changelog 污染检查 ───────────────────────────────
    LEAD_CHECK_LINES = 30
    first_lines_text = '\n'.join(lines[:LEAD_CHECK_LINES])
    for pat in CHANGELOG_LEAD_INDICATORS:
        if pat.search(first_lines_text):
            result.add(LintIssue(
                code="CHANGELOG_POLLUTION",
                severity="warn",
                message="主文件前 30 行出现 changelog/更新日志 段落，污染主文件结构",
            ))
            break

    # ── 8. auto-evolution 专项契约检查 ───────────────────────
    if is_auto_evolution_skill(path, fm):
        for issue in check_auto_evolution_contract(content, lines):
            result.add(issue)

    # ── 汇总 ────────────────────────────────────────────────
    if result.error_count > 0 or (result.warn_count > 0 and opts.strict):
        result.passed = False

    return result

# ── 输出格式化 ─────────────────────────────────────────────────────────

def format_report(results: List[LintResult], verbose: bool = False) -> str:
    out = []
    has_fail = any(not r.passed for r in results)

    if has_fail:
        out.append("=" * 60)
        out.append("  SKILL.md 门禁检查 — FAILED")
        out.append("=" * 60)
    else:
        out.append("=" * 60)
        out.append("  SKILL.md 门禁检查 — PASSED")
        out.append("=" * 60)

    for r in results:
        icon = "✅" if r.passed else "❌"
        out.append(f"\n{icon} {r.path}")
        out.append(f"   行数: {r.stats.get('lines', '?')}  |  估算 token: {r.stats.get('tokens_estimated', '?')}"
                   f"  |  代码块: {r.stats.get('code_blocks', '?')}")

        for issue in r.issues:
            if issue.severity == "error" or verbose:
                code_str = f"[{issue.code}]"
                loc = f":L{issue.line}" if issue.line else ""
                out.append(f"   {'✗' if issue.severity=='error' else '⚠'} {code_str}{loc} {issue.message}")
                if issue.snippet:
                    out.append(f"      ▶ {issue.snippet}")

    out.append("\n" + "-" * 60)
    total_errors = sum(r.error_count for r in results)
    total_warns  = sum(r.warn_count for r in results)
    out.append(f"  汇总  |  errors: {total_errors}  |  warns: {total_warns}  |  files: {len(results)}")
    out.append("-" * 60)
    return '\n'.join(out)

def format_json(results: List[LintResult]) -> str:
    return json.dumps(
        {"passed": all(r.passed for r in results), "results": [r.dict() for r in results]},
        ensure_ascii=False, indent=2,
    )

# ── 入口 ───────────────────────────────────────────────────────────────

def find_skill_files(target: str) -> List[Path]:
    """搜集待检查文件列表"""
    p = Path(target)
    if p.is_file():
        return [p]
    files = list(p.rglob("SKILL.md"))
    files = [f for f in files if '__pycache__' not in str(f)]
    return sorted(files)

def main():
    parser = argparse.ArgumentParser(
        description="SKILL.md 门禁检查工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            示例:
              python skill_lint.py check skills/dxwx/SKILL.md
              python skill_lint.py check skills/ --json
              python skill_lint.py check . --strict --report
              python skill_lint.py check . --allow-127
        """),
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    ck = sub.add_parser("check", help="检查 SKILL.md")
    ck.add_argument("targets", nargs='+', help="文件或目录路径")
    ck.add_argument("--json", action="store_true", help="输出 JSON 格式")
    ck.add_argument("--report", action="store_true", help="输出人类可读格式（默认）")
    ck.add_argument("--strict", action="store_true", help="所有 warn 视为 error")
    ck.add_argument("--allow-127", action="store_true", help="不报 127.0.0.1:N 敏感词")
    ck.add_argument("--max-lines", type=int, default=int(os.getenv("SKILL_LINT_MAX_LINES", str(DEFAULT_MAX_LINES))))
    ck.add_argument("--max-tokens", type=int, default=int(os.getenv("SKILL_LINT_MAX_TOKENS", str(DEFAULT_MAX_TOKENS))))
    ck.add_argument("--max-desc-len", type=int, default=int(os.getenv("SKILL_LINT_MAX_DESC_LEN", str(DEFAULT_MAX_DESC_LEN))))
    ck.add_argument("--max-code-lines", type=int, default=int(os.getenv("SKILL_LINT_MAX_CODE_LINES", str(DEFAULT_MAX_CODE_LINES))))

    args = parser.parse_args()

    if args.cmd == "check":
        results: List[LintResult] = []
        for target in args.targets:
            for fpath in find_skill_files(target):
                try:
                    content = fpath.read_text(encoding="utf-8")
                except Exception as e:
                    print(f"⚠ 无法读取 {fpath}: {e}", file=sys.stderr)
                    continue
                r = lint_skill(content, str(fpath), args)
                results.append(r)

        if not results:
            print("未找到任何 SKILL.md 文件", file=sys.stderr)
            sys.exit(1)

        if args.json:
            print(format_json(results))
        else:
            print(format_report(results, verbose=False))

        sys.exit(0 if all(r.passed for r in results) else 1)

if __name__ == "__main__":
    main()
