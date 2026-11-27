"""Reads the deposit details of a Cryptomus payment page. It never sends or confirms a payment."""

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

# Tron (T...) for TRON, and 0x... for EVM networks such as POLYGON.
ADDRESS_RE = re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b|\b0x[0-9a-fA-F]{40}\b")
AMOUNT_RE = re.compile(r"Amount\s*(?:Copy\s*)?([0-9]+(?:\.[0-9]+)?)\s*([A-Z]{2,10})")
NETWORK_RE = re.compile(r"Network\s*[·•]\s*([A-Za-z0-9]+)\s*\(([^)]+)\)")
EXPIRES_RE = re.compile(r"Expires in\s*(\d{1,2}):(\d{2}):(\d{2})")
CONTRACT_RE = re.compile(r"Contract address:\s*([A-Za-z0-9]{2,6}\.\.\.[A-Za-z0-9]{3,6})")
USD_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*USD\b")


class PaymentPageError(Exception):
    """The payment page does not offer what we need."""


class NetworkNotOfferedError(PaymentPageError):
    """The page does not offer this network. Small invoices hide some networks, so another one may work."""


# Preferred order: TRON is cheapest to pay, POLYGON is what Cryptomus offers for small invoices.
DEFAULT_NETWORKS = ("TRON", "POLYGON")


def parse_payment_text(text: str, now: Optional[datetime] = None) -> dict[str, object]:
    """Extracts address, amount, network and expiry from the visible text of the page."""
    now = now or datetime.now(timezone.utc)
    marker = text.find("Recipient")
    address_match = ADDRESS_RE.search(text, marker if marker >= 0 else 0)
    amount_match = AMOUNT_RE.search(text)
    if not address_match or not amount_match:
        raise PaymentPageError("Payment page has no wallet address or amount")

    network_match = NETWORK_RE.search(text)
    expires_match = EXPIRES_RE.search(text)
    contract_match = CONTRACT_RE.search(text)
    usd_match = USD_RE.search(text)
    if not expires_match:
        raise PaymentPageError("Payment page shows no expiry time")

    hours, minutes, seconds = (int(part) for part in expires_match.groups())
    expires_in = hours * 3600 + minutes * 60 + seconds
    return {
        "address": address_match.group(0),
        "amount": amount_match.group(1),
        "token": amount_match.group(2),
        "network": network_match.group(1).upper() if network_match else None,
        "standard": network_match.group(2) if network_match else None,
        "contractHint": contract_match.group(1) if contract_match else None,
        "usdAmount": usd_match.group(1) if usd_match else None,
        "expiresInSeconds": expires_in,
        "expiresAt": (now + timedelta(seconds=expires_in)).isoformat(),
    }


def _click_text(driver, text: str, timeout: float = 5) -> None:
    element = driver.ele(f"text:{text}", timeout=timeout)
    if not element:
        raise PaymentPageError(f"Payment page element not found: {text}")
    element.click()


def read_payment_details(driver, pay_url: str, currency: str = "USDT", networks=DEFAULT_NETWORKS) -> dict[str, object]:
    """Reads the deposit details of the first offered network from `networks`, in that order.

    Raises PaymentPageError listing what the page offered when none of them is available.
    Nothing is sent: the page only shows the address and amount.
    """
    problems: list[str] = []
    for network in networks:
        try:
            return _read_network(driver, pay_url, currency, network)
        except NetworkNotOfferedError as error:
            problems.append(str(error))
    raise PaymentPageError(" | ".join(problems) or "no networks to try")


def _read_network(driver, pay_url: str, currency: str, network: str) -> dict[str, object]:
    driver.get(pay_url)
    time.sleep(2)

    cookie_button = driver.ele('xpath://button[normalize-space(.)="Confirm"]', timeout=2)
    if cookie_button:
        cookie_button.click()

    _click_text(driver, "Select currency")
    time.sleep(0.5)
    currency_button = driver.ele(f'xpath://button[normalize-space(.)="{currency}"]', timeout=5)
    if not currency_button:
        raise PaymentPageError(f"Currency {currency} is not offered")
    currency_button.click()
    time.sleep(0.5)

    _click_text(driver, "Select network")
    time.sleep(0.5)
    wanted = None
    offered: list[str] = []
    for button in driver.eles("tag:button", timeout=3):
        label = " ".join((button.text or "").split())
        if not label or label in ("Proceed to the payment", "Confirm", "Partners"):
            continue
        offered.append(label)
        if wanted is None and network.lower() in label.lower():
            wanted = button
    if wanted is None:
        raise NetworkNotOfferedError(f"{network} is not offered, got: {', '.join(offered) or 'nothing'}")
    wanted.click()
    time.sleep(0.5)

    proceed = driver.ele('xpath://button[contains(., "Proceed to the payment")]', timeout=5)
    if not proceed:
        raise PaymentPageError("Proceed button not found")
    proceed.click()

    deadline = time.time() + 15
    while time.time() < deadline:
        body = driver.run_js("return document.body.innerText") or ""
        if "Recipient" in body:
            details = parse_payment_text(body)
            details["payUrl"] = pay_url
            return details
        time.sleep(0.5)
    raise PaymentPageError("Payment details did not appear in time")
