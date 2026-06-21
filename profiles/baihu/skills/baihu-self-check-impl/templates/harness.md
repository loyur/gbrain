# Harness — 验证方案

## Fresh Verification 命令序列

### 1. 编译检查（如适用）

```bash
python3 -m py_compile <modified_file>
```

预期：exit_code=0，无 stderr。

### 2. 语法/格式检查（如适用）

```bash
<!-- python3 -m flake8 <file> 或其他 -->
```

预期：exit_code=0 或符合预期。

### 3. 功能验证

```bash
<!-- 运行命令 -->
```

预期输出：
```
<!-- 期望输出 -->
```

### 4. 副作用检查

```bash
<!-- 检查是否未触碰禁止路径 -->
git diff --name-only --cached
```

预期：只包含允许改动路径内的文件。

## 手动检查项

- [ ] candidate.diff 只包含 Intent 范围内的改动
- [ ] 没有触碰禁止路径
- [ ] 没有遗留调试/临时代码
- [ ] 符合 qingshe 边界（不做 SQL/权限/删除等高后果）
