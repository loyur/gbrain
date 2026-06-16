# 全局 Skill 共享：`external_dirs` 模式

> 将用户级全局 skill（`~/.hermes/skills/`）分享给非 main profile（青龙/青蛇等）。

## 场景

创建了一个只在执行层（青龙/青蛇）使用的 skill（如 `ponytail-lazy-dev`），不想 copy 到各 profile 的私有 `skills/` 目录。

## Profile 默认 skill 加载

每个 Hermes profile 默认只加载自己 `skills/` 目录下的 skill：
- `~/.hermes/profiles/<name>/skills/` — profile 私有 skill
- `~/.hermes/skills/` — 全局 skill（main profile 默认加载，其他 profile 默认不加载）

其他 profile 的 `config.yaml` 中 `skills.external_dirs` 默认为空列表 `[]`。

## 启用方式

1. **创建 skill 到全局目录**：
   ```bash
   # skill_manage(action='create') 或 write_file 均可
   # 路径：~/.hermes/skills/<category>/<name>/SKILL.md
   ```

2. **在目标 profile 的 `config.yaml` 中添加引用**：
   ```yaml
   skills:
     external_dirs:
       - ~/.hermes/skills/
   ```

3. **验证**：目标 profile 可用 `skill_view('<name>')` 加载该 skill。

## 注意事项

- `external_dirs` 是数组，可添加多个路径
- 路径用 `~` 是安全的（Hermes 解析 home 目录）
- Skill 名在所有加载目录中必须唯一，否则加载顺序不确定
- 此配置在 `profiles/<name>/config.yaml` 中（**不走 git**，因 `.gitignore` 含 `/profiles/`）
- 修改后不需要重启任何服务，下次 profile 启动时自动加载

## 实际案例

ponytail-lazy-dev skill + 青龙/青蛇启用（2026-06-16 commit `e887dc2`）：
- Skill：`~/.hermes/skills/software-development/ponytail-lazy-dev/SKILL.md`
- 青龙：`profiles/qinglong/config.yaml` → `external_dirs: [~/.hermes/skills/]`
- 青蛇：`profiles/qingshe/config.yaml` → `external_dirs: [~/.hermes/skills/]`
- 大象/朱雀/白虎：不引用，不生效
