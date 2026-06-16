# Cron 编码错误 — bash 3.2 + 中文标点 0xEF 字节吞掉模式

> 适用症状：cron wrapper output md 报 `'utf-8' codec can't decode byte 0xbc in position N`（或 0xe6/0xef 等多字节字符的中间字节）；常见于 macOS 自带 bash 3.2 解释器跑业务脚本时。

## 1. 现象签名

| 证据 | 含义 |
|---|---|
| `~/.hermes/cron/output/<job-id>/*.md` 报 `byte 0xbc/0xef/0xe6 ... invalid start byte` | runner 解析 stdout 时 UTF-8 解码失败 |
| 实际业务逻辑（数据库写入、文件生成）通常**已成功** | exit code 非 0 仅因 runner 写 md 失败 |
| 同一份输出文件在 shell `cat` 时肉眼正常 | 字节级已损坏，文本级不可见 |
| macOS `bash --version` 显示 `3.2.x` | 命中 bash 3.2 字节吞掉 bug |

## 2. 字节吞掉机制（macOS bash 3.2 已知问题）

bash 3.2 在多字节 locale 下处理 `${VAR}` 紧邻全角中文标点（`，` U+FF0C、`；` U+FF1B、`：` U+FF1A、`（` U+FF08、`）` U+FF09 等）时，**会吞掉 3 字节 UTF-8 序列的首字节**（最常见 0xEF / 0xE6）。结果：

- 期望输出 `Tushare 任务组: ${GROUP}，日志: ${LOG_FILE}` → `${GROUP}` 整段 + `，` 首字节 0xEF 被吞
- 实际写入 `run_log` 的字节流在 `${GROUP}` 位置只剩 2 个续接字节（`bc 8c`，应是 `ef bc 8c`）
- 任意 `import` / `printf` / `echo` / `tee` 都不修复；只在 macOS bash 3.2 触发，bash 4+/5+ 不复现

**加花括号（`${VAR}`）不一定根治**——94d0737 fix 改用花括号后该 cron 18:34:01 dry-run 验证通过，但同一文件早期版本用未加花括号的 `$VAR` 时 100% 复现。修法必须实际验证，不能凭"加了花括号应该 OK"判定。

## 3. 诊断流程（5 步 3 分钟）

```bash
# 1. 定位失败时间窗的最新 run_log（不是 output md，md 只含错误摘要）
ls -t /Users/loyuruan/.hermes/logs/cron/no_agent/<job-id>*.log | head -1

# 2. 读原始字节，找出错误位置上下文
python3 -c "
data = open('<run_log>', 'rb').read()
try:
    data.decode('utf-8')
    print('All valid UTF-8 (no bug)')
except UnicodeDecodeError as e:
    print(f'pos {e.start}: byte 0x{e.object[e.start]:02x}')
    ctx = data[max(0,e.start-30):e.start+30]
    print(f'ctx bytes: {ctx!r}')
    print(f'ctx hex  : {ctx.hex()}')
    # 判段该位置前后是否有中文标签
    for i in range(e.start-30, e.start):
        if 0xe6 <= data[i] <= 0xef:  # CJK 三字节首字节范围
            tail = data[i:e.start+2]
            print(f'candidate 3-byte seq from pos {i}: {tail.hex()} (expected efbc8c for ，)')
"

# 3. 在 cron wrapper 中找带中文 + var 的 echo/printf 行
rg -nP '(echo|printf).*[一-龥].*\$' /Users/loyuruan/.hermes/scripts/cron/no_agent/<job-id>.sh
rg -nP '(echo|printf).*[一-龥]' /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/*.sh
# 重点看：变量是否在中文标点（，；：（））之前 / 紧贴

# 4. 复现：直接跑一次同样命令看输出是否含坏字节
bash -lc 'cd <workspace> && bash <script>' 2>&1 | xxd | head -40

# 5. 验证修复：改完用 `python3 -c "import sys; sys.stdout.buffer.write(open('<log>','rb').read())"`
# 能跑通 = 修复有效；traceback = 仍有坏字节
```

## 4. 修复模式（按推荐度排序）

| 方案 | 适用 | 风险 |
|---|---|---|
| **A. `${VAR}` 加花括号 + 把中文标点拆到独立 echo** | 最稳，已被 94d0737 验证 | 改动小，可读性略降 |
| **B. 整段用 `printf '%s\n' "...$VAR..."`** | 当 echo 内容复杂时 | 需注意 shell 转义 |
| **C. 整段用 `env PYTHONIOENCODING=utf-8 python3 -c '...'` 包裹** | 当脚本本身允许 | 跨平台不稳，不推荐 |
| **D. 升级 bash（brew install bash + 改 shebang）** | 长期根治 | 范围大，cron 调度侧需配套改 |

**推荐组合**：A + 验证步骤 5（修复后用 `python3 -c "open(...).read()"` 显式解码一次，确认无 traceback）。

## 5. 案例研究：run_tushare_group.sh line 187

**修复前**（commit 94d0737^-）：

```bash
echo "📡 开始执行 Tushare 任务组: $GROUP，日志: $LOG_FILE"
```

**修复后**（commit 94d0737，2026-06-15 18:37:06）：

```bash
echo "📡 开始执行 Tushare 任务组: ${GROUP}，日志: ${LOG_FILE}"
```

**字节级证据**（修复前 18:05:55 run_log，1194 字节总长）：

```
position 37: byte 0xbc
ctx (hex): e4bbbbe58aa1e7bb843a20bc8ce697a5e5bf97 3a20
ctx (utf8): ...任务组: [bc 8c]日志: ...
expect     : ...任务组: ，日志: ...
expected 3-byte seq: efbc8c (U+FF0C ，)
```

**修复后验证**：18:34:01 / 18:37:09 两次手动 dry-run 输出全部为合法 UTF-8，1207 / 1209 字节；`data.decode('utf-8')` 无异常。

## 6. 与现有 Pitfall 的关系

- 跟 `references/cron-silent-failure-2026-06-15.md` 的"wrapper 把 stderr 分流"无关——本场景 wrapper 输出正常，坏字节来自被调脚本
- 跟 `hermes-routing-brain SKILL.md` Pitfall 47（"cron 失败不分析"）正交——本案例是玄武字节级取证，**仍**不派青龙分析；Brief 落盘后派青龙按方案修
- 跟 `references/no_agent_runtime_governance-2026-06-15.md` 的"独立 venv + preflight"无关——本案例不是 venv 缺包，是 bash 3.2 字符处理 bug

## 7. 给下次 session 的 3 个提醒

1. **遇到 0xbc/0xef 字节错，先看 macOS `bash --version`**——3.2.x 命中 0xEF 吞掉模式，直接读 run_log 字节级取证，比追 shell script 逻辑快 10 倍。
2. **修复必须 dry-run 验证**——加花括号不一定根治；用 `python3 -c "open(log,'rb').read().decode('utf-8')"` 验证输出可解码，**不**信肉眼"看起来好了"。
3. **同因多 job 时合并派工**——`run_tushare_group.sh` 是 `f3287833` 和 `tushare-ths-member-weekly` 共用脚本，根因在 line 187 时只修一次即同时根治两 job，不要分别派。
