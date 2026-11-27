import unittest
from datetime import datetime, timezone

from cryptomus_pay import PaymentPageError, parse_payment_text

# Visible text of a real Cryptomus page for a 1.7 USD invoice paid in USDT on TRON.
PAGE = """cryptomus
1.71 USDT
1.7 USD / Network · TRON (TRC-20)
You pay network fee
Expires in 00:06:15
Recipient's wallet address
Copy
TARzxTnrN9KqHCVmWbTQu3ZnjVJaaNBzPc
Amount
Copy
1.71 USDT
Leave your email to receive a notification when your payment's status changes
Contract address: TR7...Lj6t
OR
Cryptomus Pay
0% FEE
WalletConnect
"""

NOW = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)


class ParsePaymentTextTest(unittest.TestCase):
    def test_reads_a_usdt_trc20_page(self) -> None:
        details = parse_payment_text(PAGE, now=NOW)
        self.assertEqual(details["address"], "TARzxTnrN9KqHCVmWbTQu3ZnjVJaaNBzPc")
        self.assertEqual(details["amount"], "1.71")
        self.assertEqual(details["token"], "USDT")
        self.assertEqual(details["network"], "TRON")
        self.assertEqual(details["standard"], "TRC-20")
        self.assertEqual(details["contractHint"], "TR7...Lj6t")
        self.assertEqual(details["expiresInSeconds"], 6 * 60 + 15)
        self.assertEqual(details["expiresAt"], "2026-11-27T12:06:15+00:00")

    def test_a_page_without_address_is_rejected(self) -> None:
        with self.assertRaises(PaymentPageError):
            parse_payment_text("0.65 USD\nExpires in 00:59:00\nSelect currency")

    def test_a_page_without_expiry_is_rejected(self) -> None:
        with self.assertRaises(PaymentPageError):
            parse_payment_text(PAGE.replace("Expires in 00:06:15", ""))


# Synthetic page text in the same layout as the TRON page above, for a POLYGON invoice.
# The real Polygon page has not been captured yet: check it against a live page before going live.
POLYGON_PAGE = """cryptomus
0.65 USDT
0.65 USD / Network · POLYGON (ERC-20)
You pay network fee
Expires in 00:45:00
Recipient's wallet address
Copy
0x53de017c64cA4c9DAbb39eaDD4c3253670B3226E
Amount
Copy
0.65 USDT
Contract address: 0xc213...8e8F
OR
"""


class ParsePolygonTextTest(unittest.TestCase):
    def test_reads_an_evm_address_on_polygon(self):
        details = parse_payment_text(POLYGON_PAGE, now=NOW)
        self.assertEqual(details["address"], "0x53de017c64cA4c9DAbb39eaDD4c3253670B3226E")
        self.assertEqual(details["amount"], "0.65")
        self.assertEqual(details["token"], "USDT")
        self.assertEqual(details["network"], "POLYGON")
        self.assertEqual(details["contractHint"], "0xc213...8e8F")
        self.assertEqual(details["expiresInSeconds"], 45 * 60)


class NetworkFallbackTest(unittest.TestCase):
    def test_takes_the_first_offered_network(self):
        from unittest import mock
        import cryptomus_pay

        calls = []

        def fake_read(driver, pay_url, currency, network):
            calls.append(network)
            if network == "TRON":
                raise cryptomus_pay.NetworkNotOfferedError("TRON is not offered, got: BSC, POLYGON")
            return {"network": network}

        with mock.patch.object(cryptomus_pay, "_read_network", side_effect=fake_read):
            result = cryptomus_pay.read_payment_details(object(), "https://pay.cryptomus.com/pay/x")
        self.assertEqual(result, {"network": "POLYGON"})
        self.assertEqual(calls, ["TRON", "POLYGON"])

    def test_reports_every_network_that_was_missing(self):
        from unittest import mock
        import cryptomus_pay

        def nothing(driver, pay_url, currency, network):
            raise cryptomus_pay.NetworkNotOfferedError(f"{network} is not offered, got: BSC")

        with mock.patch.object(cryptomus_pay, "_read_network", side_effect=nothing):
            with self.assertRaises(PaymentPageError) as ctx:
                cryptomus_pay.read_payment_details(object(), "https://pay.cryptomus.com/pay/x")
        self.assertIn("TRON is not offered", str(ctx.exception))
        self.assertIn("POLYGON is not offered", str(ctx.exception))

    def test_a_missing_currency_is_not_retried_on_other_networks(self):
        from unittest import mock
        import cryptomus_pay

        calls = []

        def no_usdt(driver, pay_url, currency, network):
            calls.append(network)
            raise PaymentPageError("Currency USDT is not offered")

        with mock.patch.object(cryptomus_pay, "_read_network", side_effect=no_usdt):
            with self.assertRaises(PaymentPageError):
                cryptomus_pay.read_payment_details(object(), "https://pay.cryptomus.com/pay/x")
        self.assertEqual(calls, ["TRON"])


if __name__ == "__main__":
    unittest.main()
