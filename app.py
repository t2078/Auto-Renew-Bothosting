#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, sys, time, requests
from seleniumbase import SB

# 环境变量配置(可以直接私库在双引号里填写)
EMAIL         = os.environ.get("EMAIL") or ""           # 邮箱必填，登录和通知使用
PASSWORD      = os.environ.get("PASSWORD") or ""        # 主用密码登录方式, 失败时才使用,必须填写
TG_CHAT_ID    = os.environ.get("TG_CHAT_ID") or ""      # TG chat id,不填写不通知，需和bot token一起填写生效
TG_BOT_TOKEN  = os.environ.get("TG_BOT_TOKEN") or ""    # TG bot token 
MANUAL_TURNSTILE = os.environ.get("MANUAL_TURNSTILE", "false").lower() == "true"
TURNSTILE_WAIT_SECONDS = max(30, int(os.environ.get("TURNSTILE_WAIT_SECONDS", "300")))

BASE_URL = "https://bot-hosting.net"

if not (EMAIL and PASSWORD):
    print("ℹ️ 未配置 EMAIL 和 PASSWORD,脚本终止。")
    sys.exit(1)

# 发送tg通知
def send_telegram_message(message: str):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("⚠️ Telegram 未配置，跳过通知")
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message}, timeout=10)
        print("✅ Telegram 通知已发送")
    except Exception as e:
        print(f"❌ Telegram 发送失败: {e}")

# 通知格式
def format_notification(status: str, extra: str = "", error: str = "", expiry_date: str = "") -> str:
    local_time = time.gmtime(time.time() + 8 * 3600)
    now = time.strftime("%Y-%m-%d %H:%M:%S", local_time)
    if '@' in EMAIL:
        name, domain = EMAIL.split('@', 1)
        if len(name) > 4:
            masked_email = f"{name[:2]}****{name[-2:]}@{domain}"
        else:
            masked_email = f"{name}@{domain}"
    else:
        masked_email = EMAIL[:2] + '****' 
    
    lines = [
        "🇫🇮 Bot-hosting 续期通知",
        "",
        f"{status}",
        f"👤 登录账户: {masked_email}",
    ]
    if expiry_date:
        lines.append(f"📅 到期时间: {expiry_date}")
    if extra:
        lines.append(extra)
    if error:
        lines.append(f"⚠️ 错误信息: {error}")
    lines.append(f"⏱️ 登录时间: {now}")
    return "\n".join(lines)

# ---------- 基础工具 ----------
def js(sb, script, default=None, errors=None):
    try:
        result = sb.execute_script(script)
        return default if result is None else result
    except Exception as e:
        if errors is not None:
            errors.append(f"execute_script: {type(e).__name__}: {e}")
        try:
            result = sb.cdp.evaluate("(function(){ " + script + " })()")
            return default if result is None else result
        except Exception as e2:
            if errors is not None:
                errors.append(f"cdp.evaluate: {type(e2).__name__}: {e2}")
            return default

# Turnstile is a human verification challenge. Detect it and stop; never click,
# solve, retrieve its token, or attempt a fallback bypass.
TURNSTILE_EXISTS_JS = """
return document.querySelector(
    'input[name="cf-turnstile-response"], iframe[src*="challenges.cloudflare.com"], .cf-turnstile'
) !== null;
"""

def wait_turnstile_present(sb, timeout=12):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if js(sb, TURNSTILE_EXISTS_JS, False):
            return True
        time.sleep(1)
    return False

def handle_turnstile(sb) -> bool:
    """Wait for a human to complete Turnstile in a visible local browser.

    This function never clicks, solves, reads, or injects a Turnstile token.
    It is deliberately disabled in non-interactive CI environments.
    """
    if not MANUAL_TURNSTILE:
        print("🛑 检测到 Turnstile；当前为安全停止模式，不尝试绕过。")
        return False
    if not sys.stdin.isatty():
        print("🛑 检测到 Turnstile；当前环境不可交互，安全停止。")
        return False

    print("⏸️ 已暂停：请在当前可见浏览器中人工完成 Turnstile。")
    print("   不要关闭浏览器；完成后回到终端按 Enter，脚本只检查验证框是否消失。")
    try:
        input("   完成人工验证后按 Enter 继续（超时前有效）：")
    except (EOFError, KeyboardInterrupt):
        print("🛑 未收到人工确认，安全停止。")
        return False

    deadline = time.time() + TURNSTILE_WAIT_SECONDS
    while time.time() < deadline:
        if not js(sb, TURNSTILE_EXISTS_JS, False):
            print("✅ 检测到验证框已消失，继续后续流程。")
            return True
        time.sleep(1)
    print(f"🛑 人工验证确认超时（{TURNSTILE_WAIT_SECONDS} 秒），安全停止。")
    return False

# 获取当前出口ip
def get_current_ip(proxy_server: str = "") -> str:
    proxies = None
    if proxy_server:
        proxies = {"http": proxy_server, "https": proxy_server}
    response = requests.get("https://api.ip.sb/ip", proxies=proxies, timeout=15)
    response.raise_for_status()
    return response.text.strip()

# 时间格式化
def format_countdown(countdown_str: str) -> str:
    try:
        h, m, _ = countdown_str.split(':')
        h = int(h)
        m = int(m)
        if h > 0:
            return f"{h}h{m}min"
        else:
            return f"{m}min"
    except:
        return countdown_str

# 归一化日期为 YYYY/MM/DD，兼容英文日期和中文“到期日期”。
DATE_RE = r"(\d{4}[/-]\d{1,2}[/-]\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})"

def normalize_date(date_str: str) -> str:
    value = date_str.strip()
    match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", value)
    if match:
        y, m, d = map(int, match.groups())
        return f"{y:04d}/{m:02d}/{d:02d}"
    match = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", value)
    if match:
        y, m, d = map(int, match.groups())
        return f"{y:04d}/{m:02d}/{d:02d}"
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)
    if match:  # en-US: MM/DD/YYYY
        m, d, y = map(int, match.groups())
        return f"{y:04d}/{m:02d}/{d:02d}"
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            from datetime import datetime
            return datetime.strptime(value, fmt).strftime("%Y/%m/%d")
        except ValueError:
            pass
    return value

def extract_expiry_date(page_source: str) -> str:
    patterns = [DATE_RE + r"\s*(?:到期(?:日期|时间)?)",
        r"(?:Expires|Expiration(?: date)?|Expiry(?: date)?|到期(?:日期|时间)?|有效期至)\s*[:：\-]?\s*" + DATE_RE,
        DATE_RE,
    ]
    for pattern in patterns:
        match = re.search(pattern, page_source, re.I)
        if match:
            return normalize_date(match.group(1))
    return None

def extract_countdown(text: str) -> str:
    patterns = [
        r"(?:Renew in|Renewal cooldown)\s*[:：]?\s*(\d{1,3}:\d{2}:\d{2})",
        r"(?:后可续期|可续期倒计时|续期倒计时|续期冷却|距离续期)\s*[:：]?\s*(\d{1,3}:\d{2}:\d{2})",
        r"(\d{1,3}:\d{2}:\d{2})\s*(?:后可续期|后可续|后续期)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1)
    return None

# 优先从 DOM 的 st-meta 元素提取到期日期 (不依赖页面语言)
def get_expiry_from_dom(sb) -> str:
    for selector in ['span.st-meta', '.st-meta', '[class*="st-meta"]']:
        try:
            if sb.is_element_present(selector):
                match = re.search(DATE_RE, sb.get_text(selector))
                if match:
                    return normalize_date(match.group(1))
        except Exception:
            pass
    return None

# 主流程
def main():
    print("#" * 25)
    print("   Bot-hosting 自动续期")
    print("#" * 25)

    IS_PROXY = os.environ.get("IS_PROXY", "false").lower() == "true"
    PROXY_SERVER = os.environ.get("PROXY_SERVER", "").strip() or "http://127.0.0.1:1080"
    HEADLESS = os.environ.get("HEADLESS", "false").lower() == "true" 

    sb_kwargs = {"uc": True, "headless": HEADLESS, "locale_code": "en-US"}

    if IS_PROXY:
        print(f"🔗 挂载代理: {PROXY_SERVER}")
        sb_kwargs["proxy"] = PROXY_SERVER
    else:
        print("🍭 未使用代理，直连访问")

    with SB(**sb_kwargs) as sb:
        try:
            ip = get_current_ip(PROXY_SERVER if IS_PROXY else "")
            print(f"📍 当前出口IP: {ip}")
        except Exception as e:
            print(f"⚠️ 获取出口 IP 失败: {e}")

        login_ok = False

        # 账号密码登录（密码不过期，唯一登录方式；整段兜异常，失败只标记 login_ok=False 走统一失败通知）
        if EMAIL and PASSWORD:
            print("🚀 启动浏览器...")
            try:
                print(f"🌐 访问 {BASE_URL}/login")
                sb.open(f"{BASE_URL}/login")
                sb.wait_for_ready_state_complete()
                sb.sleep(3)
                if wait_turnstile_present(sb):
                    if not handle_turnstile(sb):
                        send_telegram_message(format_notification("⏸️ 登录暂停", error="需要人工完成 Turnstile 验证；脚本未尝试绕过"))
                        return
                sb.click('button[type="submit"]') # 点击 Continue with email 按钮
                sb.sleep(12)  # 等待页面加载
                print(f"📧 填写邮箱...")
                sb.input('input[type="email"]', EMAIL)
                sb.sleep(1)
                print(f"🔑 填写密码...")
                sb.input('input[type="password"]', PASSWORD)
                sb.sleep(3)

                if wait_turnstile_present(sb):
                    if not handle_turnstile(sb):
                        send_telegram_message(format_notification("⏸️ 登录暂停", error="需要人工完成 Turnstile 验证；脚本未尝试绕过"))
                        return
                print("ℹ️ 未检测到 Turnstile")
                sb.sleep(1)
                sb.click('button[type="submit"]') # 点击登录按钮
                print("🖱️ 点击按钮提交登录")
                sb.sleep(6)  # 等待页面加载
                sb.wait_for_ready_state_complete()
                sb.open(f"{BASE_URL}/dash/billings")
                sb.wait_for_ready_state_complete()
                sb.sleep(3)
                current_url = sb.get_current_url()
                current_title = sb.get_title()
                print(f"📝 当前URL: {current_url}, Title: {current_title}")

                if "/dash/billings" in current_url and "/login" not in current_url and "error=" not in current_url:
                    login_ok = True
                    print("✅ Password 登录成功,当前已到达账单页")
                else:
                    print(f"❌ Password 登录后仍未到达账单页，当前URL: {current_url}")
            except Exception as e:
                    print(f"❌ Password 登录过程异常: {type(e).__name__}: {str(e)[:150]}")

        if not login_ok:
            send_telegram_message(format_notification("❌ 登录失败", error="Password 登录失败"))
            return

        # 提取当前到期日期
        sb.sleep(3)
        try:
            page_source = sb.get_page_text() + "\n" + sb.get_page_source()
        except Exception:
            page_source = sb.get_page_source()
        current_expiry = get_expiry_from_dom(sb) or extract_expiry_date(page_source)
        if current_expiry:
            print(f"📅 当前到期日期: {current_expiry}")
        else:
            print("⚠️ 未能提取当前到期日期")

        # 寻找外部续期按钮
        outer_renew_selector = None
        countdown_text = None
        possible_selectors = [
            'type:button("Renew free plan")',
            'type:button("续期")', 'button:contains("续期")',
            'button:contains("Renew free plan")',
            '[class*="btn btn-primary btn-sm"]',
        ]

        for selector in possible_selectors:
            try:
                if sb.is_element_visible(selector):
                    button_text = sb.get_text(selector)
                    # English and Chinese labels are both supported; a countdown means no renewal action yet.
                    countdown_text = extract_countdown(button_text)
                    if countdown_text:
                        print(f"⏳ 续期冷却中, 未到续期时间: '{button_text}'")
                        break
                    elif re.search(r"Renew|续期", button_text, re.I) and "后可续期" not in button_text and not js(sb,"return[...document.querySelectorAll('button')].some(b=>b.textContent.trim()=="+repr(button_text.strip())+"&&(b.disabled||b.getAttribute('aria-disabled')=='true'))",False):
                        outer_renew_selector = selector
                        print(f"✅ 续期按钮可用: '{button_text}'")
                        break
            except Exception as e:
                pass

        # 点击外部续期按钮等待弹窗
        if outer_renew_selector:
            print("🔄 点击外部续期按钮，等待验证窗口...")
            try:
                sb.sleep(2)
                sb.click(outer_renew_selector)
                sb.sleep(15)  # 等待模态框加载，可能因网络因素加载慢
            except Exception as e:
                print(f"❌ 点击外部按钮失败: {e}")
                send_telegram_message(format_notification("❌ 续期失败", error="点击外部续期按钮出错"))
                return

            # Never solve or bypass the human verification challenge.
            if wait_turnstile_present(sb):
                if not handle_turnstile(sb):
                    send_telegram_message(format_notification("⏸️ 续期暂停", error="需要人工完成 Turnstile 验证；脚本未尝试绕过"))
                    return
            print("ℹ️ 未检测到 Turnstile")

            # 点击续期按钮
            print("⏳ 等待续期按钮可用并点击...")
            time.sleep(5) 

            modal_button_clicked = False
            try:
                selector = 'div[role="dialog"] button.btn-primary' 
                sb.click(selector, timeout=8)
                modal_button_clicked = True
                print("✅ 已点击续期按钮")
            except Exception as e:
                print(f"续期按钮点击失败: {e}")

            sb.sleep(5)
            sb.refresh()
            print("⏳ 等待新的过期时间...")
            sb.wait_for_ready_state_complete()
            sb.sleep(3)

            # 提取新的到期日期和倒计时
            try:
                new_page_text = sb.get_page_text() + "\n" + sb.get_page_source()
            except Exception:
                new_page_text = sb.get_page_source()
            new_expiry = get_expiry_from_dom(sb) or extract_expiry_date(new_page_text)
            new_countdown = extract_countdown(new_page_text)
            old_date = normalize_date(current_expiry) if current_expiry else None
            new_date = normalize_date(new_expiry) if new_expiry else None
            if modal_button_clicked and old_date and new_date and new_date > old_date:
                print(f"✅ 续期成功，到期日期从 {old_date} 延长到 {new_date}")
                if new_countdown:
                    print(f"⏱️ 新的可续期倒计时: {new_countdown}")
                send_telegram_message(
                    format_notification(
                        "✅ 续期成功",
                        extra=(f"⏱️ 新的可续期倒计时: {format_countdown(new_countdown)}" if new_countdown else "到期日已确认向后延长"),
                        expiry_date=new_date
                    )
                )
            else:
                print(f"⚠️ 未能证实续期成功：旧到期日={old_date or '未读取'}，新到期日={new_date or '未读取'}；倒计时不作为成功依据")
                if new_countdown:
                    print(f"ℹ️ 页面倒计时: {new_countdown}")
                send_telegram_message(
                    format_notification(
                        "⚠️ 续期未证实",
                        extra="到期日期未确认向后延长；请手动检查",
                        expiry_date=new_date or old_date or "（未获取到）"
                    )
                )

        else:
            if countdown_text:
                friendly = format_countdown(countdown_text)
                print(f"⏳ 未到续期时间，倒计时: {countdown_text} ({friendly})")
                send_telegram_message(
                    format_notification(
                        "⏳ 未到续期时间",
                        extra=f"⏱️ 可续期时间: {friendly}后",
                        expiry_date=current_expiry or "（未获取到）"
                    )
                )
            else:
                print("ℹ️ 未找到续期按钮或倒计时，状态未知")
                send_telegram_message(
                    format_notification(
                        "ℹ️ 无需续期",
                        extra="当前状态未知，请手动检查",
                        expiry_date=current_expiry or "（未获取到）"
                    )
                )

        print("🏁 脚本执行完毕")

if __name__ == "__main__":
    main()
