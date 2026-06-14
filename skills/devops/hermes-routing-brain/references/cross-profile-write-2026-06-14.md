# Cross-Profile Write Guard — 2026-06-14 实战记录

## 症状

子 profile（xuanwu）派工写了 default profile 归属的`~/.hermes/skills/`路径，report"done"但文件**未落盘**。

## 触发条件

- 执行角色 ≠ default profile（如 xuanwu/zhuque/baihu/qinglong/qingshe）
- 目标路径在 default profile 的 `skills/` 下
- `write_file` / `patch` 工具检查到 `cross_profile` 参数未传 → 软拒绝

## 踩坑案例（玄武 Step 1 AI wiki 重组）

- 玄武(xuanwu)试图写：`~/.hermes/skills/rainevo/wiki_manager/prompts/ai/08-Agent运行经验.md`
- 路径归属：**default** profile（主大象 skills/ 目录）
- 结果：cross-profile soft guard 拒绝，文件未落盘，报告"done"但 file-mutation verifier 报错
- 主公追问后补文件：**改派 default profile（大象/m3）写**

## 修法

### 大象派工 brief 显式声明

在派工 brief 里加`## 跨 profile 路径归属`段：

```markdown
## 跨 profile 路径归属

- `skills/devops/hermes-routing-brain/` → **default** profile
- `skills/rainevo/` → **default** profile
- `profiles/xuanwu/skills/` → **xuanwu** profile
- `profiles/baihu/skills/` → **baihu** profile
```

### 写 skills/ 下文件的最佳做法

需要写 skills/ 下文件时：
1. **default profile 写**（最稳：大象/m3 当前会话就是 default）
2. 如果必须在子 profile 里写，传给子 profile 的 brief 里**显式告知归属 profile 是 default**，让子 profile 自己 `cross_profile=True`（危险——可能导致其他越界写，不推荐）
3. 或者改派 default profile（大象自做，1 次 terminal:`write_file` 工具调用即可）

### 朱雀方案中的文件归属标注

朱雀方案简表中如果涉及文件路径归属，**必须**注明：

```
- `skills/xunfei/` → default profile（这是编写新 skill）
- `profiles/qinglong/.env` → qinglong profile（这是子 profile 凭证）
```

否则大象不知道归谁写、该不该跨 profile。朱雀不跨 profile 写，但大象知道。

## 安全边界

- `cross_profile=True` 是**紧急选项**，不是日常路径
- 日常路径：default profile 写 default 归属 → **不需要** cross_profile
- 子 profile（如 xuanwu）写自己 .env/config.yaml → 自己归属 → **不需要** cross_profile
- 只有"子 profile 写 default 归属"才触发 guard
