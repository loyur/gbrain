#!/usr/bin/env python3
"""
记忆系统与主动进化系统联动接口
Memory-Evolution Bridge v1.0

功能：
1. 记忆检索接口
2. 改进结果写回
3. 版本快照与回滚
"""

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

# 路径配置
WORKSPACE = os.path.expanduser("~/.hermes")
MEMORY_DIR = os.path.join(WORKSPACE, "memory")
SNAPSHOT_DIR = os.path.join(WORKSPACE, ".memory_snapshots")

class MemoryEvolutionBridge:
    """记忆-进化系统桥接器"""
    
    def __init__(self):
        os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    
    # ========== 记忆检索 ==========
    
    def query_knowledge(self, query: str, top_k: int = 3):
        """
        检索记忆知识
        Args:
            query: 查询内容
            top_k: 返回数量
        Returns:
            list: 记忆片段
        """
        # 搜索当天记忆文件
        today = datetime.now().strftime("%Y-%m-%d")
        memory_file = os.path.join(MEMORY_DIR, f"{today}.md")
        
        results = []
        if os.path.exists(memory_file):
            with open(memory_file, 'r') as f:
                content = f.read()
                # 简单关键词匹配（后续可升级为向量检索）
                if query.lower() in content.lower():
                    results.append({
                        'source': 'daily',
                        'content': content[:500],
                        'file': memory_file
                    })
        
        # 搜索长期记忆
        longterm = os.path.join(MEMORY_DIR, "MEMORY.md")
        if os.path.exists(longterm):
            with open(longterm, 'r') as f:
                content = f.read()
                if query.lower() in content.lower():
                    results.append({
                        'source': 'longterm',
                        'content': content[:500],
                        'file': longterm
                    })
        
        return results[:top_k]
    
    def get_learnings(self):
        """获取学习记录"""
        learnings_file = os.path.join(WORKSPACE, ".learnings", "LEARNINGS.md")
        errors_file = os.path.join(WORKSPACE, ".learnings", "ERRORS.md")
        
        learnings = []
        for f in [learnings_file, errors_file]:
            if os.path.exists(f):
                with open(f, 'r') as file:
                    learnings.append({
                        'file': f,
                        'content': file.read()[:1000]
                    })
        
        return learnings
    
    # ========== 写回记忆 ==========
    
    def record_observation(self, observation: dict):
        """记录观察结果"""
        today = datetime.now().strftime("%Y-%m-%d")
        memory_file = os.path.join(MEMORY_DIR, f"{today}.md")
        
        entry = f"\n## 观察记录 {datetime.now().strftime('%H:%M:%S')}\n"
        entry += f"- 类型: {observation.get('type', 'general')}\n"
        entry += f"- 内容: {observation.get('content', '')}\n"
        
        with open(memory_file, 'a') as f:
            f.write(entry)
        
        return True
    
    # ========== 快照与回滚 ==========
    
    def create_snapshot(self, tag: str = "") -> str:
        """创建记忆快照"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        snapshot_name = f"snapshot_{timestamp}_{tag}" if tag else f"snapshot_{timestamp}"
        snapshot_path = os.path.join(SNAPSHOT_DIR, snapshot_name)
        
        # 复制记忆目录
        os.makedirs(snapshot_path, exist_ok=True)
        
        for item in os.listdir(MEMORY_DIR):
            src = os.path.join(MEMORY_DIR, item)
            if os.path.isfile(src):
                dst = os.path.join(snapshot_path, item)
                with open(src, 'r') as f_src:
                    with open(dst, 'w') as f_dst:
                        f_dst.write(f_src.read())
        
        # 保存元数据
        meta = {
            'created': timestamp,
            'tag': tag,
            'files': os.listdir(MEMORY_DIR)
        }
        with open(os.path.join(snapshot_path, "meta.json"), 'w') as f:
            json.dump(meta, f)
        
        return snapshot_path
    
    def restore_snapshot(self, snapshot_name: str) -> bool:
        """恢复快照"""
        snapshot_path = os.path.join(SNAPSHOT_DIR, snapshot_name)
        
        if not os.path.exists(snapshot_path):
            print(f"Snapshot not found: {snapshot_name}")
            return False
        
        # 恢复文件
        for item in os.listdir(snapshot_path):
            if item == "meta.json":
                continue
            src = os.path.join(snapshot_path, item)
            dst = os.path.join(MEMORY_DIR, item)
            with open(src, 'r') as f_src:
                with open(dst, 'w') as f_dst:
                    f_dst.write(f_src.read())
        
        return True
    
    def list_snapshots(self):
        """列出快照"""
        snapshots = []
        for item in os.listdir(SNAPSHOT_DIR):
            path = os.path.join(SNAPSHOT_DIR, item)
            if os.path.isdir(path):
                meta_file = os.path.join(path, "meta.json")
                if os.path.exists(meta_file):
                    with open(meta_file, 'r') as f:
                        meta = json.load(f)
                        snapshots.append({
                            'name': item,
                            'created': meta.get('created'),
                            'tag': meta.get('tag', '')
                        })
        return sorted(snapshots, key=lambda x: x['created'], reverse=True)


if __name__ == "__main__":
    bridge = MemoryEvolutionBridge()
    
    import sys
    if len(sys.argv) < 2:
        print("Usage:")
        print("  query <keyword>    - 检索记忆")
        print("  record <type> <content> - 记录观察")
        print("  snapshot [tag]     - 创建快照")
        print("  restore <name>    - 恢复快照")
        print("  list              - 列出快照")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "query":
        results = bridge.query_knowledge(sys.argv[2] if len(sys.argv) > 2 else "")
        for r in results:
            print(f"[{r['source']}] {r['content'][:200]}...")
    
    elif cmd == "record":
        if len(sys.argv) > 3:
            bridge.record_observation({
                'type': sys.argv[2],
                'content': ' '.join(sys.argv[3:])
            })
            print("Recorded!")
        else:
            print("Usage: record <type> <content>")
    
    elif cmd == "snapshot":
        tag = sys.argv[2] if len(sys.argv) > 2 else ""
        path = bridge.create_snapshot(tag)
        print(f"Snapshot created: {path}")
    
    elif cmd == "restore":
        if len(sys.argv) > 2:
            bridge.restore_snapshot(sys.argv[2])
            print("Restored!")
        else:
            print("Usage: restore <snapshot_name>")
    
    elif cmd == "list":
        for s in bridge.list_snapshots():
            print(f"  {s['name']} - {s['created']} ({s['tag']})")
    
    else:
        print(f"Unknown command: {cmd}")
