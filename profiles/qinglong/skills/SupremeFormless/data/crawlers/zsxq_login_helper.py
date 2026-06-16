"""
金斧头登录助手：打开浏览器让主公登录，保持会话不退出。
"""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

# Chrome 用户数据目录（持久化会话）
USER_DATA_DIR = Path.home() / "Library/Application Support/Google/Chrome/Default"
ZSXQ_URL = "https://wx.zsxq.com/group/28851184124151"

def main():
    print("🚀 正在打开 Chrome 浏览器...")
    print(f"📁 使用 Chrome Profile: {USER_DATA_DIR}")
    print(f"🌐 访问: {ZSXQ_URL}")
    print()
    print("请在浏览器中登录金斧头星球。")
    print("登录完成后，按 Enter 键继续...")
    print()
    print("⚠️ 重要：登录后不要关闭浏览器，保持会话活跃。")

    with sync_playwright() as p:
        # 使用持久化上下文，复用已登录的 Chrome 会话
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            headless=False,
            channel="chrome",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ]
        )

        page = context.new_page()
        page.goto(ZSXQ_URL, wait_until="networkidle")

        print("✅ 浏览器已打开，请登录金斧头星球。")
        print()
        input("登录完成后，按 Enter 键继续...")

        # 检查登录状态
        cookies = context.cookies()
        zsxq_cookies = [c for c in cookies if "zsxq" in c.get("domain", "")]

        if zsxq_cookies:
            print(f"✅ 检测到 {len(zsxq_cookies)} 个 zsxq cookie，登录成功！")
            for cookie in zsxq_cookies:
                print(f"   - {cookie['name']}: {cookie['value'][:20]}...")
        else:
            print("⚠️ 未检测到 zsxq cookie，可能登录失败。")

        print()
        print("浏览器将保持打开状态。")
        print("按 Enter 键关闭浏览器...")
        input()

        context.close()

if __name__ == "__main__":
    main()
