#!/usr/bin/env python3
"""
日度子 agent 会话裁剪
- 每天清理 xiangyu、baiqi、zhangliang、zhangjuzheng 四个 agent 的会话
- 每个保留最近 30 条
- 不动 main agent 的会话
"""
import json
import os


def trim_sessions(store_path, keep=30):
    with open(store_path) as f:
        store = json.load(f)
    if len(store) <= keep:
        return 0
    entries = sorted(store.items(), key=lambda x: x[1].get('updatedAt', 0), reverse=True)
    keep_keys = set(k for k, v in entries[:keep])
    remove_keys = set(store.keys()) - keep_keys
    removed_files = 0
    for key in remove_keys:
        session_file = store[key].get('sessionFile', '')
        if session_file and os.path.exists(session_file):
            os.remove(session_file)
            removed_files += 1
    for key in remove_keys:
        del store[key]
    with open(store_path, 'w') as f:
        json.dump(store, f, indent=2)
    return len(remove_keys)


for agent in ['xiangyu', 'baiqi', 'zhangliang', 'zhangjuzheng']:
    path = f'/Users/loyuruan/.hermes/agents/{agent}/sessions/sessions.json'
    if os.path.exists(path):
        removed = trim_sessions(path, keep=30)
        print(f'{agent}: removed {removed} sessions')
    else:
        print(f'{agent}: sessions.json not found, skipped')
