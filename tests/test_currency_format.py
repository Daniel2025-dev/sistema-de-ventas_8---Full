from __future__ import annotations

import unittest
from unittest.mock import patch

from flet_utils import format_currency


class CurrencyFormatTests(unittest.TestCase):
    def test_chilean_peso_has_dot_thousands_and_no_decimals(self) -> None:
        with patch("flet_utils.get_currency_config", return_value={"symbol": "$", "decimals": 0}):
            self.assertEqual(format_currency(15000, "org-cl"), "$15.000")
            self.assertEqual(format_currency(14100.0, "org-cl"), "$14.100")

    def test_optional_decimals_use_spanish_separators(self) -> None:
        with patch("flet_utils.get_currency_config", return_value={"symbol": "US$", "decimals": 2}):
            self.assertEqual(format_currency(1234.5, "org-us"), "US$1.234,50")
            self.assertEqual(
                format_currency(1234.5, "org-us", include_symbol=False),
                "1.234,50",
            )


if __name__ == "__main__":
    unittest.main()
