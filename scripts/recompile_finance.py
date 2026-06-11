#!/usr/bin/env python3
"""
Finance Wiki 逐篇二次编译脚本 - v2
只修改需要变更的部分，保留原始 frontmatter 格式。
"""

import os
import re
import sys
import json
from pathlib import Path
from datetime import date, datetime

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPILED_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance/compiled"

STOCK_CODE_RE = re.compile(r'^([A-Za-z0-9]{1,6}\.(SH|SZ|BJ|HK|US))')

def extract_stock_code(filename):
    stem = filename.replace('.md', '')
    parts = stem.split('-', 1)
    if len(parts) == 2 and STOCK_CODE_RE.match(parts[0]):
        return parts[0], parts[1]
    return None, None

def split_frontmatter(content):
    if not content.startswith('---'):
        return [], content
    end = content.find('---', 3)
    if end == -1:
        return [], content
    fm_text = content[:end+3]
    body = content[end+3:].lstrip('\n')
    return fm_text.split('\n'), body

def get_fm_field(fm_lines, field):
    for i, line in enumerate(fm_lines):
        m = re.match(rf'^{re.escape(field)}\s*:\s*(.*)', line)
        if m:
            val = m.group(1).strip()
            if val:
                return val, i
            collected = []
            for j in range(i+1, len(fm_lines)):
                next_line = fm_lines[j]
                if next_line.startswith('  ') or next_line.startswith('\t'):
                    collected.append(next_line.strip())
                elif next_line.strip() == '':
                    continue
                else:
                    break
            if collected:
                return '\n'.join(collected), i
            return val, i
    return None, -1

def set_fm_field(fm_lines, field, value, insert_after=None):
    val, idx = get_fm_field(fm_lines, field)
    if idx >= 0:
        fm_lines[idx] = f'{field}: {value}'
    else:
        insert_idx = len(fm_lines) - 1
        if insert_after:
            for i, line in enumerate(fm_lines):
                if line.strip().startswith(f'{insert_after}:'):
                    insert_idx = i + 1
                    break
        fm_lines.insert(insert_idx, f'{field}: {value}')

def find_sections(body):
    sections = {}
    for i, line in enumerate(body.split('\n')):
        m = re.match(r'^## (.+)', line)
        if m:
            sections[m.group(1).strip()] = i
    return sections

def recompile_stock(filepath):
    result = {'file': filepath.name, 'status': 'unchanged', 'changes': []}
    try:
        content = filepath.read_text(encoding='utf-8')
    except Exception as e:
        return {'file': filepath.name, 'status': 'error', 'error': str(e)}
    
    code, name = extract_stock_code(filepath.name)
    if not code:
        return {'file': filepath.name, 'status': 'skipped', 'reason': 'no_code'}
    
    fm_lines, body = split_frontmatter(content)
    audit_val, _ = get_fm_field(fm_lines, 'audit_status')
    if audit_val == 'recompiled':
        return {'file': filepath.name, 'status': 'already_recompiled'}
    
    changes = []
    modified = False
    
    code_val, _ = get_fm_field(fm_lines, 'code')
    if not code_val:
        set_fm_field(fm_lines, 'code', f'"{code}"', 'category')
        changes.append('added_code')
        modified = True
    
    name_val, _ = get_fm_field(fm_lines, 'name')
    if not name_val:
        set_fm_field(fm_lines, 'name', f'"{name}"', 'code')
        changes.append('added_name')
        modified = True
    
    cat_val, _ = get_fm_field(fm_lines, 'category')
    if not cat_val:
        set_fm_field(fm_lines, 'category', '"个股分析"', 'domain')
        changes.append('added_category')
        modified = True
    
    set_fm_field(fm_lines, 'audit_status', 'recompiled')
    set_fm_field(fm_lines, 'recompiled_at', f'"{TODAY}"', 'audit_status')
    changes.append('audit_status_recompiled')
    modified = True
    
    sections = find_sections(body)
    body_lines = body.split('\n')
    
    h1_idx = None
    first_h2_idx = None
    for i, line in enumerate(body_lines):
        if line.startswith('# ') and not line.startswith('## '):
            h1_idx = i
        elif line.startswith('## ') and first_h2_idx is None:
            first_h2_idx = i
    
    insert_idx = (first_h2_idx if first_h2_idx is not None else 
                  (h1_idx + 1 if h1_idx is not None else 0))
    
    new_sections = []
    
    if '基础信息' not in sections:
        new_sections.extend(['', '## 基础信息', f'- 代码：{code}', f'- 名称：{name}', ''])
        changes.append('added_基础信息')
        modified = True
    
    if not any('财务数据' in s for s in sections):
        if any(kw in body for kw in ['营收', '净利润', 'EPS', 'ROE', 'PE', '盈利预测', '年报', '季报']):
            src_val, _ = get_fm_field(fm_lines, 'sources')
            src_ref = '见来源锚点'
            if src_val and src_val != '[]' and src_val != 'None':
                m = re.search(r'"([^"]+)"', src_val)
                if m:
                    src_ref = m.group(1)
                else:
                    src_ref = src_val.strip().lstrip('- ')
            new_sections.extend(['## 财务数据', f'- 来源：{src_ref} {TODAY}', ''])
            changes.append('added_财务数据')
            modified = True
    
    if '资讯与事件' not in sections:
        new_sections.extend(['## 资讯与事件', '<!-- 按时间倒序排列 -->'])
        date_pattern = re.compile(r'(\d{4}-\d{2}-\d{2})')
        found_dates = set()
        for line in body_lines:
            for m in date_pattern.finditer(line):
                d = m.group(1)
                if d.startswith('20') and d not in found_dates:
                    found_dates.add(d)
        if found_dates:
            for d in sorted(found_dates, reverse=True)[:5]:
                new_sections.append(f'- {d}：相关内容见正文 <!-- SOURCE: compiled {TODAY} -->')
        else:
            new_sections.append('- 暂无独立资讯条目')
        new_sections.append('')
        changes.append('added_资讯与事件')
        modified = True
    
    if '冲突标注' not in sections:
        new_sections.append('## 冲突标注')
        if '冲突' in body or 'CONFLICT' in body:
            for line in body_lines:
                if ('冲突' in line or 'CONFLICT' in line) and not line.startswith('#'):
                    new_sections.append(line.strip())
        else:
            new_sections.append('<!-- 无冲突标注 -->')
        new_sections.append('')
        changes.append('added_冲突标注')
        modified = True
    
    if '来源锚点' not in sections:
        new_sections.append('## 来源锚点')
        src_val, _ = get_fm_field(fm_lines, 'sources')
        if src_val and src_val != '[]' and src_val != 'None':
            source_paths = re.findall(r'"([^"]+)"', src_val)
            if source_paths:
                for i, s in enumerate(source_paths):
                    new_sections.append(f'- [S{i+1}] {s}')
            else:
                for line in src_val.split('\n'):
                    clean = line.strip().lstrip('- ')
                    if clean:
                        new_sections.append(f'- {clean}')
        else:
            new_sections.append('- 来源信息见 frontmatter sources 字段')
        new_sections.append('')
        changes.append('added_来源锚点')
        modified = True
    
    if new_sections:
        for j, sec in enumerate(new_sections):
            body_lines.insert(insert_idx + j, sec)
    
    new_body = '\n'.join(body_lines)
    new_body = re.sub(r'\n{3,}', '\n\n', new_body)
    new_content = '\n'.join(fm_lines) + '\n\n' + new_body
    
    if modified:
        filepath.write_text(new_content, encoding='utf-8')
        result['status'] = 'recompiled'
        result['changes'] = changes
    return result

def recompile_concept(filepath):
    result = {'file': filepath.name, 'status': 'unchanged', 'changes': []}
    try:
        content = filepath.read_text(encoding='utf-8')
    except Exception as e:
        return {'file': filepath.name, 'status': 'error', 'error': str(e)}
    
    fm_lines, body = split_frontmatter(content)
    audit_val, _ = get_fm_field(fm_lines, 'audit_status')
    if audit_val == 'recompiled':
        return {'file': filepath.name, 'status': 'already_recompiled'}
    
    changes = []
    modified = False
    parent_dir = filepath.parent.name
    
    cat_val, _ = get_fm_field(fm_lines, 'category')
    if not cat_val:
        set_fm_field(fm_lines, 'category', f'"{parent_dir}"', 'domain')
        changes.append('added_category')
        modified = True
    
    if '<!-- SOURCE:' not in body and '<!-- EXPIRED:' not in body:
        body_lines = body.split('\n')
        for i, line in enumerate(body_lines):
            if line.startswith('## '):
                src_val, _ = get_fm_field(fm_lines, 'source')
                if not src_val or src_val == 'None':
                    src_val, _ = get_fm_field(fm_lines, 'sources')
                src_str = '见来源锚点'
                if src_val and src_val != 'None' and src_val != '[]':
                    m = re.search(r'"([^"]+)"', src_val)
                    if m:
                        src_str = m.group(1)
                    else:
                        src_str = src_val.strip('"')
                body_lines.insert(i+1, f'<!-- SOURCE: {src_str} {TODAY} -->')
                changes.append('added_source_annotation')
                modified = True
                break
        body = '\n'.join(body_lines)
    
    set_fm_field(fm_lines, 'audit_status', 'recompiled')
    set_fm_field(fm_lines, 'recompiled_at', f'"{TODAY}"', 'audit_status')
    changes.append('audit_status_recompiled')
    modified = True
    
    new_content = '\n'.join(fm_lines) + '\n\n' + body
    if modified:
        filepath.write_text(new_content, encoding='utf-8')
        result['status'] = 'recompiled'
        result['changes'] = changes
    return result

def recompile_other(filepath):
    result = {'file': filepath.name, 'status': 'unchanged', 'changes': []}
    try:
        content = filepath.read_text(encoding='utf-8')
    except Exception as e:
        return {'file': filepath.name, 'status': 'error', 'error': str(e)}
    
    fm_lines, body = split_frontmatter(content)
    audit_val, _ = get_fm_field(fm_lines, 'audit_status')
    if audit_val == 'recompiled':
        return {'file': filepath.name, 'status': 'already_recompiled'}
    
    changes = []
    modified = False
    parent_dir = filepath.parent.name
    
    cat_val, _ = get_fm_field(fm_lines, 'category')
    if not cat_val:
        set_fm_field(fm_lines, 'category', f'"{parent_dir}"', 'domain')
        changes.append('added_category')
        modified = True
    
    if '<!-- SOURCE:' not in body and '<!-- EXPIRED:' not in body:
        body_lines = body.split('\n')
        for i, line in enumerate(body_lines):
            if line.startswith('## ') or (line.startswith('# ') and i > 0):
                src_val, _ = get_fm_field(fm_lines, 'source')
                if not src_val or src_val == 'None':
                    src_val, _ = get_fm_field(fm_lines, 'sources')
                src_str = '见来源锚点'
                if src_val and src_val != 'None' and src_val != '[]':
                    m = re.search(r'"([^"]+)"', src_val)
                    if m:
                        src_str = m.group(1)
                    else:
                        src_str = src_val.strip('"')
                body_lines.insert(i+1, f'<!-- SOURCE: {src_str} {TODAY} -->')
                changes.append('added_source_annotation')
                modified = True
                break
        body = '\n'.join(body_lines)
    
    set_fm_field(fm_lines, 'audit_status', 'recompiled')
    set_fm_field(fm_lines, 'recompiled_at', f'"{TODAY}"', 'audit_status')
    changes.append('audit_status_recompiled')
    modified = True
    
    new_content = '\n'.join(fm_lines) + '\n\n' + body
    if modified:
        filepath.write_text(new_content, encoding='utf-8')
        result['status'] = 'recompiled'
        result['changes'] = changes
    return result

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--type', choices=['stock', 'concept', 'other', 'all'], default='all')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--batch-size', type=int, default=200)
    parser.add_argument('--run-date', default=date.today().isoformat(),
                        help='Run date in YYYY-MM-DD format (default: today)')
    parser.add_argument('--compiled-root', default=None,
                        help='Path to compiled root directory')
    parser.add_argument('--report-root', default=None,
                        help='Path to report output directory')
    args = parser.parse_args()

    global TODAY, COMPILED_ROOT, REPORT_ROOT
    TODAY = args.run_date
    COMPILED_ROOT = Path(args.compiled_root) if args.compiled_root else DEFAULT_COMPILED_ROOT
    REPORT_ROOT = Path(args.report_root) if args.report_root else (
        WORKSPACE_ROOT / "reports" / "agent_artifacts" / TODAY / "xuanwu-recompile"
    )
    
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    
    all_files = []
    file_types = {}
    
    if args.type in ('stock', 'all'):
        d = COMPILED_ROOT / '个股分析'
        if d.exists():
            for f in sorted(d.glob('*.md')):
                if f.name != 'index.md':
                    all_files.append(f)
                    file_types[str(f)] = 'stock'
    
    if args.type in ('concept', 'all'):
        for d in ['AI算力', '新能源', '高端制造', '消费医药', '周期行业', '金融地产', '汽车']:
            dp = COMPILED_ROOT / d
            if dp.exists():
                for f in sorted(dp.glob('*.md')):
                    if f.name != 'index.md':
                        all_files.append(f)
                        file_types[str(f)] = 'concept'
    
    if args.type in ('other', 'all'):
        for d in ['政策', '事件', '复盘', '市场热点', '宏观研究', '交易规则', '方法论',
                  'QMT实盘', '投资复盘', '系统运维']:
            dp = COMPILED_ROOT / d
            if dp.exists():
                for f in sorted(dp.glob('*.md')):
                    if f.name != 'index.md':
                        all_files.append(f)
                        file_types[str(f)] = 'other'
    
    if args.offset:
        all_files = all_files[args.offset:]
    if args.limit:
        all_files = all_files[:args.limit]
    
    print(f"Total: {len(all_files)}", flush=True)
    
    stats = {'total': len(all_files), 'recompiled': 0, 'already_recompiled': 0,
             'skipped': 0, 'error': 0, 'changes': {}}
    
    for i, f in enumerate(all_files):
        ft = file_types.get(str(f), 'other')
        try:
            if ft == 'stock':
                r = recompile_stock(f)
            elif ft == 'concept':
                r = recompile_concept(f)
            else:
                r = recompile_other(f)
        except Exception as e:
            r = {'file': f.name, 'status': 'error', 'error': str(e)}
        
        s = r.get('status', 'unknown')
        if s in stats:
            stats[s] += 1
        else:
            stats['error'] += 1
        
        for c in r.get('changes', []):
            stats['changes'][c] = stats['changes'].get(c, 0) + 1
        
        if (i+1) % args.batch_size == 0 or i == len(all_files)-1:
            pct = (i+1)/len(all_files)*100
            print(f"[{i+1}/{len(all_files)} {pct:.0f}%] rec={stats['recompiled']} skip={stats['skipped']} err={stats['error']}", flush=True)
            
            bn = (i+1)//args.batch_size
            (REPORT_ROOT / f'batch_{bn:03d}.json').write_text(
                json.dumps({'batch': bn, 'n': i+1, 'total': len(all_files), 'stats': stats.copy()},
                           ensure_ascii=False, indent=2), encoding='utf-8')
    
    (REPORT_ROOT / 'summary.json').write_text(
        json.dumps({'time': datetime.now().isoformat(), 'stats': stats}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    
    with open(REPORT_ROOT / 'README.md', 'w', encoding='utf-8') as fh:
        fh.write(f'# Finance Wiki 二次编译报告\n\n')
        fh.write(f'时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n\n')
        fh.write(f'| 项目 | 数量 |\n|---|---|\n')
        fh.write(f'| 总文件 | {stats["total"]} |\n')
        fh.write(f'| 已编译 | {stats["recompiled"]} |\n')
        fh.write(f'| 已是recompiled | {stats["already_recompiled"]} |\n')
        fh.write(f'| 跳过 | {stats["skipped"]} |\n')
        fh.write(f'| 错误 | {stats["error"]} |\n\n')
        fh.write(f'## 变更分布\n\n')
        for c, n in sorted(stats['changes'].items()):
            fh.write(f'- {c}: {n}\n')
    
    print(f"\nDone. {REPORT_ROOT}")

if __name__ == '__main__':
    main()
