"""Garde-fous et conversions de l'export C01-A (aucun service nécessaire)."""
import unittest

from export_c01a_postgres import as_integer_money, check_target


class C01AExportTests(unittest.TestCase):
    def test_refuse_without_explicit_allow(self):
        with self.assertRaises(ValueError):
            check_target("postgresql://user@localhost/schoolflow_e2e", None)

    def test_refuse_remote_host(self):
        with self.assertRaises(ValueError):
            check_target("postgresql://user@db.internal/schoolflow_test", "1")

    def test_refuse_production_database_name(self):
        with self.assertRaises(ValueError):
            check_target("postgresql://user@127.0.0.1/schoolflow", "1")

    def test_refuse_file_based_sqlite(self):
        with self.assertRaises(ValueError):
            check_target("sqlite:///schoolflow_e2e.db", "1")

    def test_local_test_db_is_allowed(self):
        check_target("postgresql://user@127.0.0.1:55440/schoolflow_restore_test", "1")

    def test_refuse_query_options(self):
        with self.assertRaises(ValueError):
            check_target("postgresql://user@localhost/schoolflow_test?host=remote", "1")

    def test_integer_gnf_is_preserved(self):
        self.assertEqual(as_integer_money("500000.0"), 500000)

    def test_fractional_amount_refused(self):
        with self.assertRaises(ValueError):
            as_integer_money(12.5)

    def test_negative_amount_refused(self):
        with self.assertRaises(ValueError):
            as_integer_money(-100)

    def test_nan_refused(self):
        with self.assertRaises(ValueError):
            as_integer_money(float("nan"))


if __name__ == "__main__":
    unittest.main()
