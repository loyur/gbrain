# Gitignore 否定模式父目录约束

> 发现日期：2026-06-16
> 场景：修复 `~/.hermes/.gitignore` 以让 profiles/*/skills/ 文件可被 git 追踪

## 根因

**如果父目录被 gitignore 排除，其下的任何文件都无法通过 `!` 否定模式重新包含。**

这是 git 的设计约束，而非 bug。Git 的 `git help gitignore` 明确说明：

> "It is not possible to re-include a file if a parent directory of that file is excluded. Git doesn't list excluded directories for performance reasons, so any patterns on contained files have no effect, no matter where they are defined."

## 症状

```gitignore
# ❌ 不行：/profiles/** 匹配所有子级（含目录自身），父目录被排除后 negate 永远不生效
/profiles/**
!/profiles/
!/profiles/*/
!/profiles/*/config.yaml
!/profiles/**/skills/**    # ← 不生效！profiles/qinglong/skills 的父目录 profiles/qinglong/ 已被排除
```

`git check-ignore profiles/qinglong/skills/f.txt` 始终返回 exit=0（被忽略），即使 `!/profiles/**/skills/**` 存在。

## 正确写法

**不要用 `**` 排除父目录**。用 `*` 匹配直接子级 + 逐层豁免需要包含的路径：

```gitignore
# ✅ 正确：/profiles/* 只匹配直接子级，不递归排除
/profiles/*
!/profiles/
!/profiles/*/
!/profiles/*/config.yaml
!/profiles/*/skills/          # 豁免 skills/ 目录本身
!/profiles/*/skills/*         # 豁免 skills/ 下直接文件
!/profiles/*/skills/**/*      # 豁免 skills/ 下所有递归子文件
```

## 验证命令

```bash
# 测试新文件
echo test > profiles/qinglong/skills/f.txt
git check-ignore profiles/qinglong/skills/f.txt
# 预期：exit=1（NOT ignored，已被 negate 豁免）

# 测试子目录文件
echo test > profiles/qinglong/skills/sub/g.txt
git check-ignore profiles/qinglong/skills/sub/g.txt
# 预期：exit=1

# 测试非技能文件（应被忽略）
echo test > profiles/qinglong/runtime.json
git check-ignore profiles/qinglong/runtime.json
# 预期：exit=0（被忽略，无 negate 覆盖）
```

## 关键规则速记

| 模式 | `*` | `**` |
|------|-----|------|
| 匹配范围 | 单个目录层级 | 递归所有层级 |
| 是否排除父目录 | 否（仅匹配直接子级） | **是**（匹配递归导致父目录被排除） |
| negate 可生效 | ✅ 可以 | ❌ 不行 |

## 适用场景

- 需要排除某个目录下的大部分文件，但保留特定子树（如 `profiles/**` 排除全部，但保留 `skills/`）
- 配置仓库的 `.gitignore` 需要精细豁免

## 反例识别

- `git check-ignore <file>` 返回 exit=0 但你有明确 negate 规则 → 检查是否是 `**` 模式导致父目录排除
- 投递时 review_gate 报 "The following paths are ignored by one of your .gitignore files" + hint: Use -f → 检查 `.gitignore` 是否用了 `**`
- `git add <file>` 需要 `-f` 且预期不应需要 → 检查父目录排除
