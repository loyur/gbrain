#!/bin/zsh
# weekly_skill_upgrade_sunday.sh — 每周日 01:00 检查外部 skill/插件更新
# 不升级 Hermes 核心；只检查可外部更新的组件
# 派工：2026-06-01 大象 main 17:36 主公明示；17:46 主公补约束；18:11 主公纠正 3 组件的真实使用方式
# 18:11 主公揭示真实使用方式（修正 v2 的 Git 仓假设）：
#   - codegraph             → 第 1 块 npm（npm 全局包 @colbymchenry/codegraph；也是 SmallCode code graph 后端）
#   - CloakBrowser          → 第 6 块 vendored（本地缓存 $HOME/.cloakbrowser/chromium-*；无 git；上游探测 npm view / pip show）
#   - Understand-Anything   → 第 3 块 git-based（保持 v2：candidate + active 双副本；独立 cron 0417dad0 负责 fetch+merge）
# 6 个组件 + 1 vendored + 1 核心 映射：
#   - hermes-lark         → 第 1 块 npm（已存在）
#   - smallcode             → 第 1 块 npm（已存在）
#   - codegraph             → 第 1 块 npm（v2 错放在第 3 块；18:11 纠正为 npm 全局 @colbymchenry/codegraph）
#   - omlx (bundled)        → 第 5 块 bundled（已存在；版本同 Hermes；runtime 已迁移到 llama.cpp）
#   - Understand-Anything   → 第 3 块 git-based（v2 对：candidate + active；独立 cron 0417dad0 负责 fetch+merge）
#   - CloakBrowser          → 第 6 块 vendored（v2 错放在第 3 块；18:11 纠正为本地 $HOME/.cloakbrowser/ 状态探测）
#   - Hermes 核心         → 第 7 块（原第 6 块；只报告不更新）
set -uo pipefail
# 注意：不设 set -e，脚本内部函数自己处理退出码

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$WORKSPACE/logs"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LOG_FILE="$LOG_DIR/weekly_skill_upgrade_${TIMESTAMP}.log"
REPORT_FILE="$LOG_DIR/weekly_skill_upgrade_report_${TIMESTAMP}.md"
mkdir -p "$LOG_DIR"

# 各类组件的本地/远端探测超时（秒），避免单点卡住整个报告
FETCH_TIMEOUT=10
PIP_INDEX_TIMEOUT=20

# Git 仓库报告函数：传入 label + 路径 + extra_note
#   $1 label       显示名
#   $2 repo_path   仓库路径
#   $3 extra_note  备注
# 自动探测 origin/HEAD 默认分支（main/master 都支持）；本仓无 origin 时标 "(无 origin)"
print_git_repo_status() {
    local label="$1"
    local repo_path="$2"
    local extra_note="$3"

    if [ ! -d "$repo_path" ]; then
        echo "| $label | $repo_path | ❌ 目录不存在 | - | - | - | $extra_note |"
        return
    fi
    if [ ! -d "$repo_path/.git" ]; then
        echo "| $label | $repo_path | ❌ 非 git 仓库 | - | - | - | $extra_note |"
        return
    fi

    local local_head
    local_head=$(git -C "$repo_path" rev-parse HEAD 2>/dev/null || echo "?")
    local remote_head
    local remote_branch
    if git -C "$repo_path" remote get-url origin >/dev/null 2>&1; then
        timeout $FETCH_TIMEOUT git -C "$repo_path" fetch origin 2>/dev/null || true
        # 自动探测 origin/HEAD 默认分支（main / master 都能识别）
        remote_branch=$(git -C "$repo_path" symbolic-ref refs/remotes/origin/HEAD 2>/dev/null | sed 's@^refs/remotes/origin/@@' || echo "main")
        remote_head=$(git -C "$repo_path" rev-parse "origin/${remote_branch}" 2>/dev/null || echo "?")
    else
        remote_branch="-"
        remote_head="(无 origin)"
    fi
    if [ "$local_head" = "$remote_head" ] || [ "$remote_head" = "(无 origin)" ]; then
        echo "| $label | $repo_path | ✅ 已是最新 / 无远端 | ${local_head:0:8} | ${remote_head:0:8} | 0 | $extra_note |"
    else
        local pending
        pending=$(git -C "$repo_path" log --oneline "HEAD..origin/${remote_branch}" 2>/dev/null | wc -l | tr -d ' ')
        echo "| $label | $repo_path | ⚠️ 有更新 (+${pending}) | ${local_head:0:8} | ${remote_head:0:8} | 待 fetch/merge | $extra_note |"
    fi
}

{
    echo "# Skill/插件版本检查报告 — $(date '+%F %T %Z')"
    echo ""

    # ============================================================
    # 1. npm 全局包
    # ============================================================
    # 包含 codex / smallcode / opencode-ai / hermes-lark / codegraph
    # 18:11 纠正：codegraph (@colbymchenry/codegraph) 是 npm 全局包，
    #   同时是 SmallCode code graph 后端（agents/qingshe/agent/SOUL.md 引用；
    #   config.yaml 的 smallcode-local / wiki-local / llama 三个 provider 依赖）。
    #   v2 错误放到第 3 块 Git 仓；18:11 挪回第 1 块。
    # hermes-lark 2026.4.10 → 2026.5.20（远落后，季度级更新）
    # smallcode 1.5.0 → 1.6.0
    # codegraph 上游版本：npm view @colbymchenry/codegraph version
    echo "## npm 全局包"
    echo ""

    for pkg in "@openai/codex" "smallcode" "opencode-ai" "@larksuite/hermes-lark" "@colbymchenry/codegraph"; do
        current=$(npm ls -g --depth=0 "$pkg" 2>/dev/null | grep -o "@[^@]*$" | grep -o "[0-9].*" || echo "?")
        latest=$(npm view "$pkg" version 2>/dev/null || echo "?")
        if [ "$current" = "$latest" ]; then
            echo "✅ $pkg: $current (已是最新)"
        elif [ "$current" = "?" ] || [ "$latest" = "?" ]; then
            echo "❓ $pkg: 无法获取版本信息"
        else
            echo "⚠️ $pkg: Current=$current, Latest=$latest"
        fi
    done

    # ============================================================
    # 2. pip 关键包（venv: mlx-lm 与 venv: omlx）
    # ============================================================
    echo ""
    echo "## pip 包"
    echo ""

    # 2a. mlx-lm venv：只关心 mlx-lm 主包
    VENV_MLX="${WORKSPACE}/venvs/mlx-lm/bin/pip3"
    if [ -x "$VENV_MLX" ]; then
        for pkg in "mlx-lm"; do
            current=$("$VENV_MLX" show "$pkg" 2>/dev/null | grep "^Version:" | awk '{print $2}' || echo "?")
            if [ "$current" = "?" ]; then
                echo "❓ mlx-lm/$pkg: 未安装"
                continue
            fi
            latest=$(timeout $PIP_INDEX_TIMEOUT "$VENV_MLX" index versions "$pkg" 2>/dev/null | grep "^Available" | head -1 | sed 's/.*: *//' | sed 's/,.*//' || echo "timeout_or_error")
            if [ "$latest" = "timeout_or_error" ]; then
                echo "❓ mlx-lm/$pkg: $current (最新版本获取失败/超时)"
            elif [ "$current" = "$latest" ]; then
                echo "✅ mlx-lm/$pkg: $current (已是最新)"
            else
                echo "⚠️ mlx-lm/$pkg: Current=$current, Latest=$latest"
            fi
        done
    else
        echo "❌ mlx-lm venv pip 不存在"
    fi

    # 2b. omlx venv：omlx 主包（editable install, source in _forks/omlx）
    # omlx 是 bundled plugin 的服务端依赖，主要随 Hermes 升级而升级
    # 报告策略：本地版本 vs PyPI latest；若不一致标 informational（手动决策）
    VENV_OMLX="${WORKSPACE}/venvs/omlx/bin/pip3"
    if [ -x "$VENV_OMLX" ]; then
        current=$("$VENV_OMLX" show "omlx" 2>/dev/null | grep "^Version:" | awk '{print $2}' || echo "?")
        latest=$(timeout $PIP_INDEX_TIMEOUT "$VENV_OMLX" index versions "omlx" 2>/dev/null | grep "^Available" | head -1 | sed 's/.*: *//' | sed 's/,.*//' || echo "timeout_or_error")
        if [ "$current" = "?" ]; then
            echo "❓ omlx/omlx: 未安装"
        elif [ "$latest" = "timeout_or_error" ]; then
            echo "❓ omlx/omlx: $current (PyPI latest 获取失败/超时；omlx 主要随 bundled plugin 升级)"
        elif [ "$current" = "$latest" ]; then
            echo "✅ omlx/omlx: $current (pip=PyPI latest；bundled 升级由 Hermes 核心带动)"
        else
            echo "ℹ️ omlx/omlx: Current=$current, PyPI.Latest=$latest (omlx 主要随 bundled plugin 升级，pip upgrade 不会自动接管 bundled；如要跟 PyPI 需手动重装)"
        fi
    else
        echo "❌ omlx venv pip 不存在"
    fi

    # ============================================================
    # 3. Git-based Skills（多仓库表格）
    # ============================================================
    # 18:11 纠正后，本块只保留真正用 Git 仓方式管理的仓库（v2 错放的本块组件已挪走）：
    #   - workspace（主仓，含 rainevo / SupremeFormless / omlx _forks）
    #   - Understand-Anything candidate（独立 cron 0417dad0 周日 01:20 写入点）
    #   - Understand-Anything active（运行时实际使用）
    # 已从本块移除：
    #   - codegraph → 挪回第 1 块（npm 全局 @colbymchenry/codegraph；不是 Git 仓）
    #   - CloakBrowser → 挪到第 6 块（vendored 本地缓存 $HOME/.cloakbrowser/；无 git）
    # 注：Understand-Anything 已有独立 cron 负责实际 fetch+merge；本块只读 HEAD 状态做报告
    echo ""
    echo "## Git-based Skills"
    echo ""
    echo "| Skill | 路径 | 状态 | 本地HEAD | 远程HEAD | 待拉取 | 备注 |"
    echo "|---|---|---|---|---|---|---|"

    # 3a. workspace 主仓库（含 rainevo / SupremeFormless / omlx _forks）
    print_git_repo_status "workspace (含 rainevo/SupremeFormless)" "$WORKSPACE" "主仓"

    # 3b. Understand-Anything 候选 checkout（cron 0417dad0 写入点）
    UNDERSTAND_HOME="${UNDERSTAND_ANYTHING_HOME:-$HOME/.understand-anything}"
    print_git_repo_status "Understand-Anything (candidate)" "$UNDERSTAND_HOME/candidate/repo" "源: github.com/Lum1104/Understand-Anything；周日 01:20 独立 cron 0417dad0 写入此目录"

    # 3c. Understand-Anything 活动 checkout（运行时实际使用）
    print_git_repo_status "Understand-Anything (active)" "$UNDERSTAND_HOME/repo" "源: 手动激活后指向此目录；candidate 同步后需人工审核切换"

    # ============================================================
    # 4. MCP Servers
    # ============================================================
    echo ""
    echo "## MCP Servers"
    echo ""
    echo "| Server | 类型 | 说明 |"
    echo "|---|---|---|"
    echo "| zhipu-web-search | SaaS | 远程服务，无版本管理 |"
    echo "| zhipu-web-reader | SaaS | 远程服务，无版本管理 |"
    echo "| rainevo (ghost) | 本地 | 版本随 rainevo skill 更新 |"
    echo "| codegraph (colbymchenry/codegraph) | npm 全局 + 本地 codegraph.db | 18:11 纠正：非 git 仓，是 npm 全局包；见第 1 块；运行时 bin: /opt/homebrew/bin/codegraph；本地 DB: $HOME/.hermes/state/smallcode-codegraph/graph.db |"

    # ============================================================
    # 5. Bundled Plugins（随 Hermes 发布，版本同 Hermes）
    # ============================================================
    echo ""
    echo "## Bundled Plugins（内嵌，版本同 Hermes）"
    echo ""
    # omlx 和 hermes-weixin 是随 hermes 发布的 bundled plugin，无独立 npm 版本
    oc_version=$(hermes --version 2>/dev/null | head -1 || echo "?")
    echo "| 插件 | 状态 | 版本 |"
    echo "|---|---|---|"
    echo "| omlx | 内嵌 | $oc_version |"
    echo "| hermes-weixin | 内嵌 | $oc_version |"

    # ============================================================
    # 6. Vendored Browsers / 自定义二进制（v2 新增；18:11 主公纠正后从原第 3 块抽出）
    # ============================================================
    # 18:11 主公纠正：CloakBrowser 不是 Git 仓，是本地 vendored 缓存。
    #   雪球/酒研/财报爬虫的浏览器后端，被这些脚本引用：
    #     skills/SupremeFormless/data/crawlers/{jiuyan,xueqiu,fxbaogao}_crawler.py
    #     scripts/crawling/run_xueqiu.sh
    #     sentiment/xueqiu_sentiment.py
    #     tests/test_xueqiu_proxy_pool.py
    #     scripts/crawling/benchmark_browser_backends.py
    #   本地状态在 $HOME/.cloakbrowser/，含 chromium-<ver> 子目录 + .last_update_check
    #   上游可能在 npm（cloakbrowser）或 pip（cloakbrowser）；先 which 探测
    echo ""
    echo "## Vendored Browsers / 自定义二进制"
    echo ""
    echo "| 组件 | 状态 | 路径/版本 | 上游版本 | 备注 |"
    echo "|---|---|---|---|---|"

    if [ -d "$HOME/.cloakbrowser" ]; then
        cb_dir="$HOME/.cloakbrowser"
        cb_chromium=$(ls -d "$cb_dir"/chromium-* 2>/dev/null | head -1)
        if [ -n "$cb_chromium" ]; then
            cb_ver=$(basename "$cb_chromium" | sed 's/^chromium-//')
        else
            cb_ver="(未解压)"
        fi
        cb_last=$(stat -f %m "$cb_dir/.last_update_check" 2>/dev/null || echo "")
        if [ -n "$cb_last" ] && [ "$cb_last" != "0" ]; then
            cb_days=$(( ( $(date +%s) - cb_last ) / 86400 ))
            if [ "$cb_days" -gt 7 ]; then
                echo "| CloakBrowser 本地缓存 | ⚠️ ${cb_days}天未检查 | $cb_chromium | - | 建议重跑 installer 检查更新 |"
            elif [ "$cb_days" -gt 3 ]; then
                echo "| CloakBrowser 本地缓存 | ℹ️ ${cb_days}天前检查 | $cb_chromium | - | - |"
            else
                echo "| CloakBrowser 本地缓存 | ✅ ${cb_days}天前检查 | $cb_chromium | - | - |"
            fi
        else
            echo "| CloakBrowser 本地缓存 | ❓ .last_update_check 不存在 | $cb_chromium | - | - |"
        fi
    else
        echo "| CloakBrowser | ❌ 未安装 ($HOME/.cloakbrowser 不存在) | - | - | - |"
    fi

    # 上游版本探测：先 which 探测走 npm 还是 pip
    cb_upstream=""
    if command -v cloakbrowser >/dev/null 2>&1; then
        # 走 PATH（可能是 npm 全局 shim 或 pip script）
        cb_v=$(cloakbrowser --version 2>/dev/null | head -1 || echo "?")
        cb_path=$(command -v cloakbrowser)
        # 推断走 npm 还是 pip
        if echo "$cb_path" | grep -q "node_modules/.bin"; then
            cb_source="npm"
        elif echo "$cb_path" | grep -qE "bin|python"; then
            cb_source="pip"
        else
            cb_source="path"
        fi
        cb_upstream="installed=$cb_v ($cb_source: $cb_path)"
    else
        # cloakbrowser 不在 PATH：查 npm registry 和 PyPI 上游版本
        cb_npm=$(npm view cloakbrowser version 2>/dev/null || echo "")
        cb_pip=$("${WORKSPACE}/venvs/omlx/bin/pip3" show cloakbrowser 2>/dev/null | grep "^Version:" | awk '{print $2}' || echo "")
        if [ -n "$cb_npm" ] && [ -n "$cb_pip" ]; then
            cb_upstream="上游 npm=$cb_npm / pip=$cb_pip（本机未安装）"
        elif [ -n "$cb_npm" ]; then
            cb_upstream="上游 npm=$cb_npm（本机未安装；pip 上未找到）"
        else
            cb_upstream="上游未找到 npm/cloakbrowser（仅本机缓存）"
        fi
    fi
    echo "| CloakBrowser 上游 | ℹ️ 版本探测 | - | $cb_upstream | - |"

    # ============================================================
    # 7. Hermes（只报告不更新；v2 原第 6 块顺延为第 7 块）
    # ============================================================
    echo ""
    echo "## Hermes 核心（只报告，不自动更新）"
    echo ""
    current=$oc_version
    latest=$(npm view hermes version 2>/dev/null || echo "?")
    if [ "$current" = "$latest" ]; then
        echo "✅ Hermes: $current (已是最新，跳过)"
        echo "   bundled: omlx + hermes-weixin 同步"
    else
        echo "ℹ️ Hermes: Current=$current, Latest=$latest（手动更新）"
        echo "   bundled: omlx + hermes-weixin 同步"
    fi

    # ============================================================
    # 汇总
    # ============================================================
    echo ""
    echo "---"
    echo ""
    update_count=$(grep -c "^⚠️" "$REPORT_FILE" 2>/dev/null || echo 0)
    info_count=$(grep -c "^ℹ️" "$REPORT_FILE" 2>/dev/null || echo 0)
    if [ "$update_count" -gt 0 ]; then
        echo "**汇总：⚠️ ${update_count} 个组件有可用更新；ℹ️ ${info_count} 项需手动决策**"
    else
        echo "**汇总：✅ 全部已是最新（ℹ️ ${info_count} 项 informational）**"
    fi

} > "$REPORT_FILE" 2>&1

# 同时写入 log
cat "$REPORT_FILE"

echo ""
echo "Report saved to: $REPORT_FILE"
echo "Log saved to: $LOG_FILE"
