#!/usr/bin/env python3
"""
Wiki 个股分析文件审计脚本 — 批量扫描器 (AUDIT ONLY)

**此脚本为 AUDIT ONLY 工具，不会修改任何文件。**

扫描 compiled 目录下所有 .md 文件，检测以下污染规则，输出报告：
1. `## 冲突与待核实` section（标题存在即报告）
2. `## Manual Notes` section（标题存在即报告）
3. cross_references 字段异常（嵌套 JSON 解析失败 / 字段为空 / 格式异常）

报告输出到: ~/.hermes/state/audit/wiki_cleanup_report.md

用法:
  python3 wiki_cleanup_batch.py
  python3 wiki_cleanup_batch.py [batch_idx] [batch_count]
    不传参 = 扫描所有文件
    传 batch_idx batch_count = 只扫描第 batch_idx 批（从0开始）
"""
import re, sys, os, glob, json
from datetime import datetime

# AUDIT ONLY — 此脚本绝不写入任何 compiled 路径
COMPILED_DIR = os.path.expanduser(
    "~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/个股分析"
)
REPORT_PATH = os.path.expanduser("~/.hermes/state/audit/wiki_cleanup_report.md")

# 污染检测规则
DETECT_SECTIONS = [
    '冲突与待核实',
    'Manual Notes',
]


def detect_section(filepath, content, section_name):
    """检测指定 section 是否存在，返回 (found, line_start, line_end) 或 (False, None, None)。"""
    lines = content.split('\n')
    pattern = re.compile(r'^#+\s+' + re.escape(section_name) + r'\s*$')
    for i, line in enumerate(lines):
        if pattern.match(line.strip()):
            start = i + 1  # 1-indexed
            end = start
            for j in range(i + 1, len(lines)):
                if re.match(r'^#+\s+', lines[j].strip()):
                    break
                end = j + 1
            return True, start, end
    return False, None, None


def detect_cross_references(filepath, content):
    """检测 cross_references 字段异常，返回异常描述列表。"""
    anomalies = []
    if not content.startswith('---'):
        return anomalies
    try:
        fm_end = content.index('---', 3)
    except ValueError:
        return anomalies
    fm_raw = content[3:fm_end].strip()

    # 查找 cross_references 字段
    cr_match = re.search(r'cross_references:\s*(.*)', fm_raw, re.DOTALL)
    if not cr_match:
        return anomalies

    cr_value = cr_match.group(1).strip()

    # 空字段
    if not cr_value or cr_value == '""' or cr_value == "''":
        anomalies.append("empty field (no value)")
        return anomalies

    # 尝试解析为 JSON
    if cr_value.startswith('{'):
        try:
            parsed = json.loads(cr_value)
            # 检查结构是否合理
            if not isinstance(parsed, dict):
                anomalies.append(f"parsed as non-dict type: {type(parsed).__name__}")
            else:
                # 检查是否有灌水数据（非空列表/非标准键）
                standard_keys = {'related_topics', 'same_sector', 'same_theme'}
                actual_keys = set(parsed.keys())
                extra_keys = actual_keys - standard_keys
                if extra_keys:
                    anomalies.append(f"non-standard keys: {', '.join(sorted(extra_keys))}")
                # 检查是否有非空引用
                for key, val in parsed.items():
                    if isinstance(val, list) and len(val) > 0:
                        anomalies.append(f"field '{key}' has {len(val)} entries (potential water injection)")
                    elif isinstance(val, str) and val.strip():
                        anomalies.append(f"field '{key}' has non-empty string value")
                    elif isinstance(val, dict) and val:
                        anomalies.append(f"field '{key}' has nested dict with {len(val)} entries")
        except json.JSONDecodeError as e:
            anomalies.append(f"nested JSON parse error: {e}")
    else:
        # 非标准格式
        anomalies.append(f"non-JSON format (starts with '{cr_value[:20]}')")

    return anomalies


def audit_file(filepath):
    """审计单个文件，返回发现列表。每个发现是 (type, description, line_start, line_end)。"""
    full_path = os.path.join(COMPILED_DIR, filepath)
    if not os.path.exists(full_path):
        return None

    with open(full_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if not content.strip():
        return []

    findings = []

    for sec_name in DETECT_SECTIONS:
        found, start, end = detect_section(filepath, content, sec_name)
        if found:
            findings.append(('section', f'`## {sec_name}` section found', start, end))

    cr_anomalies = detect_cross_references(filepath, content)
    for anomaly in cr_anomalies:
        findings.append(('cross_references', f'cross_references: {anomaly}', None, None))

    return findings


def build_report(results, total_scanned):
    """构建 markdown 报告内容。"""
    lines = [
        "# Wiki Cleanup Audit Report",
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "Mode: audit-only (no files modified)",
        "",
        "## Summary",
        f"- Total scanned: {total_scanned} files",
    ]

    count_conflict = sum(1 for _, findings in results if any(f[0] == 'section' and '冲突与待核实' in f[1] for f in findings))
    count_manual = sum(1 for _, findings in results if any(f[0] == 'section' and 'Manual Notes' in f[1] for f in findings))
    count_cr = sum(1 for _, findings in results if any(f[0] == 'cross_references' for f in findings))
    files_with_findings = sum(1 for _, findings in results if findings)

    lines.append(f"- Files with `## 冲突与待核实`: {count_conflict}")
    lines.append(f"- Files with `## Manual Notes`: {count_manual}")
    lines.append(f"- Files with cross_references anomalies: {count_cr}")
    lines.append(f"- Files with any findings: {files_with_findings}")
    lines.append("")
    lines.append("## Findings")

    if not any(findings for _, findings in results):
        lines.append("")
        lines.append("No findings. All files are clean.")

    for filepath, findings in results:
        if not findings:
            continue
        lines.append("")
        lines.append(f"### File: {filepath}")
        for ftype, desc, lstart, lend in findings:
            if lstart and lend:
                lines.append(f"- ⚠️ {desc} (lines {lstart}-{lend})")
            else:
                lines.append(f"- ⚠️ {desc}")

    lines.append("")
    lines.append("---")
    lines.append(f"*Report generated by wiki_cleanup_batch.py (audit-only mode)*")

    return '\n'.join(lines)


def main():
    # AUDIT ONLY — 不接受任何写入类参数
    FORBIDDEN_FLAGS = {'apply', 'fix', 'write', 'dry-run'}
    for arg in sys.argv:
        if arg.lstrip('-') in FORBIDDEN_FLAGS:
            print(f"ERROR: This is an AUDIT ONLY tool. The '{arg}' option is not supported.", file=sys.stderr)
            sys.exit(1)

    args = [a for a in sys.argv[1:] if not a.startswith('--')]

    files = sorted(glob.glob(os.path.join(COMPILED_DIR, '*.md')))
    files = [os.path.basename(f) for f in files]

    # 按文件大小降序排列（优先检查大文件）
    files_with_size = [(f, os.path.getsize(os.path.join(COMPILED_DIR, f))) for f in files]
    files_with_size.sort(key=lambda x: -x[1])
    files = [f for f, _ in files_with_size]

    if args:
        batch_idx = int(args[0])
        batch_count = int(args[1]) if len(args) > 1 else 20
        start = batch_idx * batch_count
        end = start + batch_count
        files = files[start:end]
        print(f"Auditing batch {batch_idx}: files[{start}:{end}] ({len(files)} files)")

    total_scanned = len(files)
    results = []

    for i, fname in enumerate(files):
        findings = audit_file(fname)
        if findings is None:
            continue
        results.append((fname, findings))
        if findings:
            print(f"  [{i+1}/{total_scanned}] ⚠️ {fname}: {len(findings)} finding(s)")
        else:
            if not args:  # 只在全量扫描时显示 clean
                print(f"  [{i+1}/{total_scanned}] ✓ {fname}: clean")

    report = build_report(results, total_scanned)

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, 'w', encoding='utf-8') as f:
        f.write(report)

    print(f"\nAudit complete. {total_scanned} files scanned.")
    print(f"Report written to: {REPORT_PATH}")

    # 返回非零退出码如果有发现
    if any(findings for _, findings in results):
        print(f"\n⚠️  {sum(1 for _, f in results if f)} file(s) have findings.")
        sys.exit(0)  # audit-only: 不以退出码表示错误，仅报告


if __name__ == '__main__':
    main()
