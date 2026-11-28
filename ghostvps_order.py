"""Order a GhostVPS proxy product through the client console.

Uses GoogleRecaptchaBypass's RecaptchaSolver on login and checkout.
By default runs as a dry-run and stops before clicking the final order button;
pass --submit to create the invoice.
"""

import argparse
import json
import os
import re
import sys
import time
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from DrissionPage import ChromiumOptions, ChromiumPage

from cryptomus_pay import read_payment_details
from RecaptchaSolver import RecaptchaSolver

LOGIN_URL = "https://console.ghostvps.com/clientarea.php"
DEFAULT_PRODUCT_URL = (
    "https://console.ghostvps.com/store/proxy/datacenter-proxy?language=english"
)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Set {name} in the environment or .env file")
    return value


def solve_captcha_if_present(driver: ChromiumPage, stage: str) -> bool:
    anchor = driver.ele(
        "xpath://iframe[contains(@src, '/recaptcha/api2/anchor')]", timeout=3
    )
    if not anchor:
        log(f"[{stage}] captcha not present")
        return False
    started_at = time.time()
    RecaptchaSolver(driver).solveCaptcha()
    log(f"[{stage}] reCAPTCHA solved in {time.time() - started_at:.2f}s")
    return True


def click_first(driver: ChromiumPage, selectors: list[str], timeout: float = 5) -> None:
    for selector in selectors:
        element = driver.ele(selector, timeout=timeout)
        if element:
            element.click()
            return
    raise RuntimeError(f"Could not find any clickable element matching: {selectors}")


def wait_for_url_match(driver: ChromiumPage, pattern: str, timeout: float = 15) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if re.search(pattern, driver.url):
            return True
        time.sleep(0.5)
    return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Place (or dry-run) a GhostVPS proxy order."
    )
    parser.add_argument(
        "--product-url",
        default=DEFAULT_PRODUCT_URL,
        help="Store product URL to add to cart.",
    )
    parser.add_argument(
        "--traffic",
        default="1GB",
        help="Substring to match in the traffic <select> option (default: 1GB).",
    )
    parser.add_argument(
        "--payment",
        default="cryptomusgateway",
        choices=["cryptomusgateway", "nowpayments"],
        help="WHMCS payment gateway value (default: cryptomusgateway).",
    )
    parser.add_argument(
        "--submit",
        action="store_true",
        help="Actually submit the order and create an unpaid invoice.",
    )
    parser.add_argument(
        "--pay-details",
        action="store_true",
        help="After the invoice is created, read the Cryptomus deposit address (USDT, TRON). Nothing is sent.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the final result as JSON to stdout.",
    )
    return parser.parse_args()


def main() -> None:
    load_dotenv()
    args = parse_args()
    login = required_env("GHOSTVPS_LOGIN")
    password = required_env("GHOSTVPS_PASSWORD")

    options = ChromiumOptions()
    browser_path = os.getenv("CHROME_PATH")
    if browser_path:
        options.set_browser_path(browser_path)
    options.set_argument("-no-first-run")
    options.set_argument("-no-default-browser-check")
    options.set_argument("-disable-background-mode")
    options.set_argument("-accept-lang=en-US")
    if os.getenv("DOCKER") == "1" or sys.platform.startswith("linux"):
        options.set_argument("--no-sandbox")
        options.set_argument("--disable-dev-shm-usage")
        options.set_argument("--disable-gpu")
    options.auto_port()

    driver = ChromiumPage(addr_or_opts=options)
    try:
        # 1. Login
        driver.get(LOGIN_URL)
        if "/login" in driver.url or driver.ele("#inputEmail", timeout=2):
            driver.ele("#inputEmail").input(login)
            driver.ele("#inputPassword").input(password)
            solve_captcha_if_present(driver, "login")
            driver.ele("#login").click()
            time.sleep(3)
            if "/login" in driver.url:
                alert = driver.ele(".alert", timeout=1)
                page_message = alert.text.strip() if alert else "no visible error message"
                raise RuntimeError(f"Login failed: {page_message}")
        log(f"[login] url={driver.url}")

        # 2. Add product to cart
        driver.get(args.product_url)
        time.sleep(2)
        log(f"[product] url={driver.url}")

        # 3. Select traffic option (only when requested, e.g. proxy plans; virtual numbers have none)
        selected_traffic = ""
        if args.traffic:
            selected_traffic = driver.run_js(
                """
                const needle = arguments[0].toLowerCase();
                const sel = [...document.querySelectorAll('select')].find(s =>
                  [...s.options].some(o => o.text.toLowerCase().includes(needle))
                );
                if (!sel) return null;
                const opt = [...sel.options].find(o => o.text.toLowerCase().includes(needle));
                sel.value = opt.value;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                return opt.text.trim();
                """,
                args.traffic,
            )
            if not selected_traffic:
                raise RuntimeError(f"Traffic option matching '{args.traffic}' not found")
            log(f"[config] selected={selected_traffic}")
        else:
            log("[config] traffic option skipped")

        # 4. Continue to checkout
        if not re.search(r"cart\.php\?a=checkout", driver.url):
            click_first(
                driver,
                ["#btnCompleteProductConfig", "text:Далее", "text:Continue"],
                timeout=5,
            )
            if not wait_for_url_match(driver, r"cart\.php\?a=checkout", timeout=10):
                raise RuntimeError(f"Did not reach checkout page; current URL: {driver.url}")
        log(f"[checkout] url={driver.url}")

        # 5. Select payment method and accept Terms of Service
        checkout_state = driver.run_js(
            """
            const gateway = arguments[0];
            const pay = document.querySelector(`input[value="${gateway}"]`);
            if (!pay) return { error: `payment gateway ${gateway} not found` };
            if (!pay.checked) (pay.closest('label') || pay).click();
            const tos = document.querySelector('#accepttos');
            if (tos && !tos.checked) (tos.closest('label') || tos).click();
            return {
              paymentChecked: !!pay.checked,
              tosChecked: tos ? !!tos.checked : true,
            };
            """,
            args.payment,
        )
        if isinstance(checkout_state, dict) and checkout_state.get("error"):
            raise RuntimeError(checkout_state["error"])
        log(f"[checkout] state={checkout_state}")
        time.sleep(1)

        # 6. Solve checkout captcha
        solve_captcha_if_present(driver, "checkout")

        result: dict[str, object] = {
            "status": "dry_run",
            "productUrl": args.product_url,
            "traffic": selected_traffic,
            "paymentMethod": args.payment,
            "checkoutUrl": driver.url,
            "invoiceId": None,
            "invoiceUrl": None,
            "paymentUrl": None,
        }

        if args.submit:
            click_first(
                driver,
                ["#btnCompleteOrder", "text:Завершить заказ", "text:Complete Order"],
                timeout=5,
            )
            if not wait_for_url_match(driver, r"viewinvoice\.php\?id=\d+", timeout=15):
                alert = driver.ele(".alert-danger, .errorbox", timeout=1)
                msg = alert.text.strip() if alert else "unknown error"
                raise RuntimeError(
                    f"Order did not redirect to invoice (url={driver.url}): {msg}"
                )

            invoice_url = driver.url
            invoice_id = parse_qs(urlparse(invoice_url).query).get("id", [None])[0]
            payment_url = driver.run_js(
                """
                const form = [...document.forms].find(f =>
                  /cryptomus|nowpayments/i.test(f.getAttribute('action') || '')
                );
                return form ? form.getAttribute('action') : null;
                """
            )
            result.update(
                {
                    "status": "invoice_created",
                    "invoiceId": invoice_id,
                    "invoiceUrl": invoice_url,
                    "paymentUrl": payment_url,
                }
            )
            log(f"[invoice] id={invoice_id} url={invoice_url} paymentUrl={payment_url}")

            result["payment"] = None
            result["paymentError"] = None
            if args.pay_details:
                # The invoice exists either way. A missing network is reported, not raised,
                # so the caller can refuse the order with a clear reason.
                try:
                    if not payment_url:
                        raise RuntimeError("Invoice page has no payment form")
                    result["payment"] = read_payment_details(driver, payment_url)
                    log(f"[payment] details read for invoice {invoice_id}")
                except Exception as error:
                    result["paymentError"] = str(error)
                    log(f"[payment] {error}")

        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(
                f"status={result['status']} traffic={result['traffic']} "
                f"invoiceId={result['invoiceId']} paymentUrl={result['paymentUrl']}"
            )
    finally:
        driver.close()


if __name__ == "__main__":
    main()
