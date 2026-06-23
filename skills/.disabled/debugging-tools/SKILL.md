---
name: debugging-tools
description: Debug Python and Node.js processes — pdb, debugpy (DAP), node --inspect (CDP), remote-pdb — with platform-specific recipes for Hermes gateway, TUI, and subprocesses.
version: 1.0.0
author: Hermes Agent
platforms: [linux, macos]
metadata:
  hermes:
    tags: [debugging, python, nodejs, pdb, debugpy, cdp, breakpoints]
    related_skills: [systematic-debugging]
---

# Debugging Tools

A unified reference for debugging Python and Node.js processes via Hermes. Covers pdb REPL, debugpy remote DAP, and Node.js inspector (CDP).

## Policy: Start Simple

| Situation | Tool | 
|---|---|
| Quick value inspection | `print()` / `logging.debug` |
| Local Python process | `breakpoint()` → pdb REPL (Recipe 1) |
| Python pytest failure | `--pdb -p no:xdist` (Recipe 3) |
| Running Python process (gateway, daemon) | `remote-pdb` via `set_trace()` + `nc` (Recipe 5) |
| Python remote DAP with IDE | `debugpy` listen + VS Code attach (Recipe 5) |
| Node.js script | `node inspect` (Node Quick Ref) |
| Node.js running process (TUI) | `kill -SIGUSR1 <pid>` + `node inspect -p <pid>` |
| Post-mortem on exception | `pdb.post_mortem()` or `node --inspect-brk` |

## Python: pdb Quick Reference

Inside any pdb prompt (`(Pdb)`):

| Command | Action |
|---|---|
| `n` | next line (step over) |
| `s` | step into |
| `r` | return from function |
| `c` | continue |
| `unt N` | continue until line N |
| `ll` | list full function source |
| `w` | where (stack trace) |
| `u` / `d` | move up/down in stack |
| `p expr` | print expression |
| `pp expr` | pretty-print |
| `display expr` | auto-print on every stop |
| `b file:line` | set breakpoint |
| `cl N` | clear breakpoint N |
| `!stmt` | execute arbitrary Python |
| `interact` | full Python REPL in current scope |

### Recipe 1: Local breakpoint

```python
def compute(x):
    breakpoint()    # drops into pdb here
    return x + 1
```

**Don't forget to remove before committing:** `rg -n 'breakpoint\\(\\)' --type py`

### Recipe 2: Launch script under pdb

```bash
python -m pdb path/to/script.py arg1
# Then in (Pdb):
(Pdb) b path/to/script.py:42
(Pdb) c
```

### Recipe 3: Debug pytest

```bash
# On failure:
scripts/run_tests.sh tests/test_file.py::test_name --pdb -p no:xdist

# Show locals in tracebacks:
scripts/run_tests.sh tests/test_file.py --showlocals --tb=long
```

Note: pdb does NOT work under xdist. Always add `-p no:xdist` or run with `-n 0`.

### Recipe 4: Post-mortem on exception

```python
import pdb, sys
try:
    run_the_thing()
except Exception:
    pdb.post_mortem(sys.exc_info()[2])
```

Or wrap a whole script: `python -m pdb -c continue script.py`

### Recipe 5: Remote debugging

**Option A: `remote-pdb` (cleanest for terminal agents)**

```bash
pip install remote-pdb
```

In code:
```python
from remote_pdb import set_trace
set_trace(host="127.0.0.1", port=4444)   # blocks until connection
```

From terminal: `nc 127.0.0.1 4444` → you get a `(Pdb)` prompt.

**Option B: `debugpy` (DAP, for IDE attachment)**

```bash
pip install debugpy
```

In code:
```python
import debugpy
debugpy.listen(("127.0.0.1", 5678))
debugpy.wait_for_client()
```

Or launch without source edit: `python -m debugpy --listen 127.0.0.1:5678 --wait-for-client script.py`

IDE launch.json:
```json
{
  "name": "Attach debugpy",
  "type": "debugpy",
  "request": "attach",
  "connect": { "host": "127.0.0.1", "port": 5678 }
}
```

**Option C: Attach to running PID:**

```bash
python -m debugpy --listen 127.0.0.1:5678 --pid <pid>
```

(May need `echo 0 | sudo tee /proc/sys/kernel/yama/ptrace_scope` on hardened kernels.)

## Node.js: `node inspect` Quick Reference

Launch paused: `node inspect script.js` or `node --inspect-brk script.js`

Inside `debug>` prompt:

| Command | Action |
|---|---|
| `c` / `cont` | continue |
| `n` / `next` | step over |
| `s` / `step` | step into |
| `o` / `out` | step out |
| `pause` | pause running code |
| `sb('file.js', 42)` | set breakpoint at line 42 |
| `bt` | backtrace (call stack) |
| `list(5)` | show 5 lines around current position |
| `watch('expr')` | evaluate expr on every pause |
| `repl` | drop into REPL (type JS) |
| `exec expr` | evaluate once |
| `.exit` | quit |

### Attaching to Running Node Process

```bash
kill -SIGUSR1 <pid>                    # enable inspector
curl -s http://127.0.0.1:9229/json/list  # find WS URL
node inspect ws://127.0.0.1:9229/<uuid>  # attach
```

Start with inspector from beginning: `node --inspect script.js` or `node --inspect-brk script.js`

For TypeScript via tsx: `node --inspect-brk --import tsx script.ts`

### Programmatic CDP (scriptable)

```bash
npm i -g chrome-remote-interface
```

See the CDP driver script in `references/cdp-driver-example.md` for setting breakpoints, dumping scopes, and capturing heap snapshots programmatically.

### Debugging Hermes ui-tui

```bash
# Launch TUI in background, find PID
hermes --tui &
TUI_PID=$(pgrep -f 'ui-tui/dist/entry' | head -1)

# Enable inspector on running Node
kill -SIGUSR1 "$TUI_PID"
node inspect -p "$TUI_PID"
```

For pre-launch debugging (stop at entry): `node --inspect-brk dist/entry.js`

### Heap Snapshots and CPU Profiles

Swap Debugger for `HeapProfiler` / `Profiler` in the CDP driver. See `references/heap-cpu-profile-cdp.md` for a complete driver script.

## Hermes-Specific Debugging

### Gateway (`gateway/run.py`)

Long-lived process. Use `remote-pdb` at a handler or `debugpy` with `--wait-for-client`.

### `_SlashWorker` subprocess

Same pattern — `remote-pdb` with `set_trace()` inside the worker's `exec` path. The worker persists across commands, so the first trigger blocks until you connect.

### TUI Gateway

Use `node inspect` with `kill -SIGUSR1` (see Node section above) or `remote-pdb` in the Python gateway backend.

## Common Pitfalls

1. **pdb under pytest-xdist silently hangs.** Always use `-p no:xdist` or `-n 0`.
2. **`breakpoint()` in CI/TTY hangs.** Never commit it. Add pre-commit grep.
3. **`PYTHONBREAKPOINT=0`** disables all `breakpoint()` calls. Check env if breakpoints aren't hitting.
4. **Node `--inspect` vs `--inspect-brk`.** The former doesn't pause; attach before execution completes. Use `--inspect-brk` to stop at first line.
5. **Node port collisions.** Default 9229. Pass `--inspect=0` for random port; read actual URL from `/json/list`.
6. **Sourcemaps for TypeScript.** `node inspect` CLI does not follow sourcemaps; break in `dist/*.js` or use a CDP client that does.
7. **`scripts/run_tests.sh` strips credentials and sets `HOME=<tmpdir>`.** Debug with raw `pytest` first to reproduce, then re-confirm under the wrapper.
8. **Forking / multiprocessing.** pdb does not follow forks. Each child needs its own `breakpoint()` or `set_trace()`.

## Verification Checklist

- [ ] Confirm debugpy installed: `python -c "import debugpy; print(debugpy.__version__)"`
- [ ] Node inspector port listening: `curl -s http://127.0.0.1:9229/json/list`
- [ ] First breakpoint actually hits (not blocked by env var, xdist, or timing)
- [ ] Post-debug: no stray `breakpoint()` / `set_trace()` in committed code
- [ ] `rg -n 'breakpoint\\(\\)|set_trace\\(|debugpy\\.listen' --type py` returns nothing