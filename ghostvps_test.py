import os
import sys
import time

from dotenv import load_dotenv
from DrissionPage import ChromiumOptions, ChromiumPage

from RecaptchaSolver import RecaptchaSolver


TARGET_URL = "https://console.ghostvps.com/clientarea.php"


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Set {name} in the project .env file")
    return value


def main() -> None:
    load_dotenv()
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
        driver.get(TARGET_URL)
        driver.ele("#inputEmail").input(login)
        driver.ele("#inputPassword").input(password)

        started_at = time.time()
        RecaptchaSolver(driver).solveCaptcha()
        print(f"reCAPTCHA solved in {time.time() - started_at:.2f} seconds")

        driver.ele("#login").click()
        time.sleep(3)

        if "/login" in driver.url:
            alert = driver.ele(".alert", timeout=1)
            page_message = alert.text.strip() if alert else "no visible error message"
            raise RuntimeError(
                f"Login did not complete. Page message: {page_message}"
            )

        print(f"Login succeeded; current URL: {driver.url}")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
