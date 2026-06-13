# Chrome Cookie Extraction on macOS — Detailed Reference

> Extracted from practice: zsxq.com cookie refresh for automated posting workflow.

## Quickest Approach: browser-cookie3 with explicit cookie_file path

```bash
pip3 install browser-cookie3
```

```python
import browser_cookie3, os, json

cj = browser_cookie3.chrome(
    cookie_file=os.path.expanduser(
        "~/Library/Application Support/Google/Chrome/Default/Cookies"
    )
)

# Filter by domain
target_cookies = [c for c in cj if 'example.com' in c.domain]
for c in target_cookies:
    print(f"  {c.name}={c.value[:60]}..." if len(c.value or '') > 60 else f"  {c.name}={c.value}")

# Save to JSON for reuse
cookies_dict = {c.name: c.value for c in target_cookies if c.value}
cookies_dict["updated_at"] = "2026-06-13T15:00:00+08:00"
Path("/path/to/cookies.json").write_text(json.dumps(cookies_dict, indent=2))
```

**Key tip:** Always pass `cookie_file=` explicitly. Without it, `browser-cookie3` probes all
browser backends (Chromium, Firefox, Brave, etc.) and triggers Keychain prompts for each.
With the explicit path, single-file SQLite-mmap works reliably once Keychain permission is
granted.

**Output example:**
```
Found 4 zsxq cookies:
  .zsxq.com | zsxq_access_token=<redacted-zsxq-access-token>
  .zsxq.com | _c_WBKFRo=<redacted-cookie-value>
  .zsxq.com | abtest_env=product
```

### Pitfall: Chrome running without CDP

Even though the user has Chrome open and logged into the target site:
- Check CDP: `curl -s http://127.0.0.1:9222/json` → returns `404 Not Found` if CDP not started
- Most Chrome instances are NOT started with `--remote-debugging-port`
- Restarting Chrome with CDP kills the user's session — avoid

### Pitfall: Cookie-only injection insufficient for SPA login state

For web apps like wx.zsxq.com, setting cookies alone is NOT enough. The SPA checks
`localStorage.getItem('zsxq_access_token')` in addition to cookies. You need to either:
1. Set both cookie AND localStorage → `context.add_init_script()` in Playwright/CloakBrowser
2. Or, more reliably: use CloakBrowser non-headless (`headless=False, humanize=True`) instead of Playwright

**The real blocker is headless detection**, not credentials. CloakBrowser non-headless bypasses it.

## Full Decryption Procedure (PBKDF2 fallback)

Use this when `browser-cookie3` fails or hangs.

### Step 1: Check if CDP is available

```bash
# Check if Chrome is listening on CDP port
curl -s http://127.0.0.1:9222/json
curl -s http://127.0.0.1:9222/json/version
lsof -i -P -n | grep 9222
```

If these return `404 Not Found`, Chrome is running but CDP is **not** enabled.

### Step 2: Read encrypted cookies directly from SQLite

```python
import sqlite3, os

db_path = os.path.expanduser('~/Library/Application Support/Google/Chrome/Default/Cookies')
conn = sqlite3.connect(db_path)
cur = conn.cursor()

cur.execute("SELECT host_key, name, encrypted_value FROM cookies WHERE host_key LIKE '%.example.com'")
for row in cur.fetchall():
    print(f"  {row[0]:40s} | {row[1]:30s} | enc_len={len(row[2])}")
```

### Step 3: Decrypt with AES-128-CBC (macOS)

```python
import sqlite3, os, base64
from Cryptodome.Cipher import AES
from Cryptodome.Protocol.KDF import PBKDF2
from Cryptodome.Util.Padding import unpad
import keyring

# ⚠️ macOS Chrome uses AES-128-CBC with PBKDF2, NOT GCM!

# Get keychain password — use as UTF-8 bytes, DO NOT base64-decode
password_str = keyring.get_password('Chrome Safe Storage', 'Chrome')

# Derive AES key via PBKDF2
v10_key = PBKDF2(password_str.encode('utf-8'), b'saltysalt', 16, 1003)

# Read and decrypt
db_path = os.path.expanduser('~/Library/Application Support/Google/Chrome/Default/Cookies')
conn = sqlite3.connect(db_path)
cur = conn.cursor()
cur.execute("SELECT name, encrypted_value FROM cookies WHERE host_key LIKE '%.example.com'")

for name, ev in cur.fetchall():
    if ev[:3] != b'v10':
        continue
    cipher = AES.new(v10_key, AES.MODE_CBC, b' ' * 16)
    decrypted = cipher.decrypt(ev[3:])  # strip "v10" prefix
    plaintext = unpad(decrypted, AES.block_size)
    cookie_value = plaintext[32:].decode('utf-8')  # strip 32-byte integrity prefix
    print(f"{name} = {cookie_value}")
```

### Decryption Format Summary

| Aspect | macOS (Chrome v127+ — confirmed on v149) | Windows |
|--------|-------------------------------------------|---------|
| Cipher | AES-128-CBC | AES-256-GCM |
| Key derivation | PBKDF2, 1003 iterations, salt=`b'saltysalt'` | DPAPI-decrypted from Local State |
| Key source | Keychain: service=`Chrome Safe Storage`, account=`Chrome` | `Local State` JSON, `os_crypt.encrypted_key` |
| IV | `b' ' * 16` (16 spaces, fixed) | From encrypted data (nonce, 12 bytes) |
| Integrity check | 32-byte prefix in decrypted plaintext (strip) | GCM auth tag (automatic) |
| Padding | PKCS7 | Not applicable (GCM mode) |

### Common Pitfalls

| Issue | Cause | Fix |
|-------|-------|-----|
| `MAC check failed` | Using AES-GCM on macOS cookies | Use AES-CBC mode |
| `Padding is incorrect` | Using base64-decoded keychain password | Use Keychain string as UTF-8 in PBKDF2 |
| Empty `value` column | Chrome stores values in `encrypted_value` | Read `encrypted_value` column and decrypt |
| `browser-cookie3` hangs | No `cookie_file=` passed, probes all backends | Pass explicit `cookie_file=` path |
| CDP returns 404 | Chrome not started with `--remote-debugging-port` | Use `browser-cookie3` or PBKDF2 instead |

### Known Quirks

| Issue | Cause | Workaround |
|-------|-------|------------|
| `security` command hangs | macOS Keychain approval dialog | User must click "Allow" on screen |
| `keyring.get_password()` hangs | First-time Keychain access | Run from terminal once to authorize |
| Cookie `value` column is always empty | Chrome moved to `encrypted_value` | Use `encrypted_value` with decryption |

### What Not to Do

- Do NOT start a second Chrome instance with `--user-data-dir` — won't have user's session
- Do NOT `killall Chrome` to restart with `--remote-debugging-port` — destroys active session
- Do NOT state "Chrome tool is broken" or "CDP doesn't work" as permanent constraints

## Session History

- **2026-06-13**: zsxq.com cookies expired, discovered encrypted cookie format v10, confirmed Chrome v149 uses macOS Keychain exclusively for encryption key, Keychain access blocks non-interactively
- **2026-06-13 (2nd session)**: Successfully extracted cookies via `browser-cookie3` with explicit `cookie_file=` path — worked without hanging. Credentials saved to `~/.config/zsxq_cookies.json`.
- **2026-06-13 (same session)**: Discovered that even with correct cookies + localStorage, Playwright headless and CloakBrowser headless both get detected by zsxq SPA (shows paywall). Only CloakBrowser `headless=False, humanize=True` bypasses detection.
