---
name: credential-management
description: "Obtain, refresh, and manage credentials needed for automated workflows — cookies, API tokens, OAuth tokens, and browser session state."
version: 1.0.0
author: Elephant (Hermes)
platforms: [macos, linux]
metadata:
  hermes:
    tags: [credentials, cookies, browser, automation, oauth, token-refresh]
    related_skills: [hermes-routing-brain, hermes-multi-role-system]
---

# Credential Management

## Overview

Automated workflows (cron jobs, headless scripts, API integrations) need credentials that expire. This skill covers patterns for obtaining fresh credentials from the user's browser sessions and other sources.

**Core principle:** Never hardcode credentials. Always extract from source or prompt for them, and handle expiry gracefully.

## When to Use

- Cron jobs that post to web services (zsxq.com, social media, etc.) need cookies
- API tokens expired and need refresh
- User's browser session has the login but the automation scripts don't
- Setting up a new automated workflow that needs service credentials

## General Workflow

1. **Identify what credentials are needed** — cookie names, token types, scopes
2. **Check existing credential store** — env vars, .env, config files, cron job history
3. **Try Chrome cookie extraction** (see reference below) — most reliable for web session tokens
4. **Fall back to user** — if automatic methods fail, tell the user exactly what to copy and where

---

## Chrome Cookie Extraction (macOS)

### Database Location

```
~/Library/Application Support/Google/Chrome/Default/Cookies
```

### Encryption Format (Chrome v127+ on macOS)

Cookies are stored in an SQLite database with **AES-128-CBC** encryption (v10 format). Note: macOS uses **CBC mode**, NOT GCM (GCM is used on Windows/Linux).

| Offset | Size | Content |
|--------|------|---------|
| 0 | 3 bytes | Version tag (`v10`) |
| 3 | n-3 bytes | AES-128-CBC ciphertext (always block-aligned, PKCS7 padded) |

The encryption key is **derived** from a macOS Keychain entry using PBKDF2:

| Parameter | Value |
|-----------|-------|
| Keychain service | `Chrome Safe Storage` |
| Keychain account | `Chrome` |
| Keychain password | Raw string (NOT base64-decoded; use as UTF-8 bytes) |
| PBKDF2 password | Keychain password bytes (the string "TRpx7O0Bk8zCikNU2JIZwQ==" used as UTF-8, NOT decoded) |
| PBKDF2 salt | `b'saltysalt'` |
| PBKDF2 length | 16 bytes (AES-128) |
| PBKDF2 iterations | 1003 (macOS) |
| AES IV | `b' ' * 16` (16 spaces) |
| Decrypted data layout | First 32 bytes = integrity check (discard), rest = actual cookie value |

### Keychain Access

Keychain access from non-interactive/headless sessions will show a macOS dialog asking the user to approve. Two workarounds:

- **Ask the user to approve** the dialog on their screen
- **Or run the extraction in background** (`terminal(background=true)`) and wait for the dialog to appear

### Preferred: browser-cookie3 with explicit path (simplest)

```bash
pip3 install browser-cookie3
```

```python
import browser_cookie3, os

# CRITICAL: pass explicit cookie_file path — avoids Keychain prompt hang
cj = browser_cookie3.chrome(
    cookie_file=os.path.expanduser(
        "~/Library/Application Support/Google/Chrome/Default/Cookies"
    )
)
for c in cj:
    if 'target.domain' in c.domain:
        print(f"{c.name}={c.value}")
```

Without the explicit path, `browser-cookie3` probes all backends and triggers Keychain dialogs.
With it, single-file access typically succeeds once permission was granted.

### Fallback: Manual PBKDF2 decryption

```bash
# Get key from Keychain (will prompt dialog)
security find-generic-password -a "Chrome" -s "Chrome Safe Storage" -w

# Python libs
# - pycryptodomex: AES-128-CBC decryption
# - keyring: Pythonic Keychain access
```

### Full Decryption Script (macOS, Chrome v127+)

```python
import sqlite3, os
from Cryptodome.Cipher import AES
from Cryptodome.Protocol.KDF import PBKDF2
from Cryptodome.Util.Padding import unpad
import keyring

# Step 1: Get Keychain password as string (NOT base64-decoded)
password_str = keyring.get_password('Chrome Safe Storage', 'Chrome')
# password_str is e.g. "TRpx7O0Bk8zCikNU2JIZwQ==" — use as-is

# Step 2: Derive AES key with PBKDF2
v10_key = PBKDF2(password_str.encode('utf-8'), b'saltysalt', 16, 1003)

# Step 3: Read encrypted cookies from SQLite
db_path = os.path.expanduser('~/Library/Application Support/Google/Chrome/Default/Cookies')
conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
cur = conn.cursor()

cur.execute("SELECT name, encrypted_value FROM cookies WHERE host_key LIKE '%.example.com'")
for name, ev in cur.fetchall():
    if ev[:3] != b'v10':
        continue
    
    # Step 4: Decrypt with AES-128-CBC, IV = 16 spaces
    cipher = AES.new(v10_key, AES.MODE_CBC, b' ' * 16)
    decrypted = cipher.decrypt(ev[3:])  # strip "v10" prefix
    
    # Step 5: Remove PKCS7 padding
    plaintext = unpad(decrypted, AES.block_size)
    
    # Step 6: Strip 32-byte integrity check prefix
    cookie_value = plaintext[32:].decode('utf-8')
    print(f"{name} = {cookie_value}")
```

### CDP (Chrome DevTools Protocol) — when available

If Chrome was started with `--remote-debugging-port=<port>`, cookies can be extracted via CDP:
```python
import requests
pages = requests.get(f'http://127.0.0.1:{port}/json').json()
# Connect via WebSocket to a page and execute: document.cookie
```

**Critical note:** Chrome `pid 434` on this system listens on port 9222 but does NOT respond to CDP endpoints (`/json` returns 404). CDP is only available when Chrome is explicitly started with `--remote-debugging-port`. Do not infer CDP availability from port being open.

## Fallback: Ask the User

When all automatic methods fail:
```markdown
请打开 Chrome DevTools (F12) → Console，执行：
copy(document.cookie)

然后把结果发给我。
```

Also request: open `Application → Cookies → <domain>` in DevTools and copy all cookie key-value pairs.

## References

- `references/chrome-cookie-extraction.md` — detailed Chrome cookie extraction procedure with code examples
