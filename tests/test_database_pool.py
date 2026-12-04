from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import database


class DatabasePoolRecoveryTests(unittest.TestCase):
    def tearDown(self) -> None:
        database._pool = None

    def test_closed_global_pool_is_replaced(self) -> None:
        database._pool = Mock(closed=True)
        replacement = Mock(closed=False)
        pool_class = Mock(return_value=replacement)

        with patch.dict("sys.modules", {"psycopg_pool": Mock(ConnectionPool=pool_class)}):
            result = database._postgres_pool()

        self.assertIs(result, replacement)
        replacement.wait.assert_called_once_with(timeout=20)

    def test_failed_pool_initialization_is_not_retained(self) -> None:
        candidate = Mock(closed=True)
        candidate.wait.side_effect = RuntimeError("database unavailable")
        pool_class = Mock(return_value=candidate)

        with patch.dict("sys.modules", {"psycopg_pool": Mock(ConnectionPool=pool_class)}):
            with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                database._postgres_pool()

        self.assertIsNone(database._pool)
        candidate.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
