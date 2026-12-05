"""Tests de contrat SQL C01-A par simulation stricte de curseur, sans connexion.

Évalue les séquences SQL, les paramètres liés, le contexte RLS et le rollback
sur succès ET échec. La recette PostgreSQL réelle demeure obligatoire.
"""
import unittest

from export_c01a_postgres import extract


TENANTS = {
    "school-a": "11111111-1111-4111-8111-111111111111",
    "school-b": "22222222-2222-4222-8222-222222222222",
}


class FakeCursor:
    def __init__(self, *, role="schoolflow_app", bypass=False, foreign=0, missing=False):
        self.role = role
        self.bypass = bypass
        self.foreign = foreign
        self.missing = missing
        self.calls = []
        self.last = ""
        self.params = None
        self.tenant_context = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self.last = " ".join(query.split())
        self.params = params
        self.calls.append((self.last, params))
        if "set_config(" in self.last:
            self.tenant_context = params[0]

    def fetchone(self):
        s = self.last
        if "FROM pg_roles" in s:
            return (self.role, False, self.bypass)
        if "FROM tenants WHERE" in s:
            return (0 if self.missing else 1,)
        if "FROM students WHERE tenant_id::text <>" in s:
            return (self.foreign,)
        if "SELECT count(" in s:
            return (3,)
        raise AssertionError(f"requête fetchone inconnue : {s[:120]}")

    def fetchall(self):
        s = self.last
        if "FROM invoices WHERE" in s:
            return [("INV-001", 100, 60)]
        if "FROM payments p" in s:
            return [("INV-001", 60)]
        raise AssertionError(f"requête fetchall inconnue : {s[:120]}")


class FakeConnection:
    def __init__(self, **opts):
        self.cur = FakeCursor(**opts)
        self.rollbacks = 0

    def cursor(self):
        return self.cur

    def rollback(self):
        self.rollbacks += 1


class ReadonlyTransactionTests(unittest.TestCase):
    def test_two_tenants_export_and_rollback(self):
        conn = FakeConnection()
        result = extract(conn, TENANTS)
        self.assertEqual(len(result["tenants"]), 2)
        self.assertEqual([x["key"] for x in result["tenants"]], ["school-a", "school-b"])
        self.assertEqual(result["tenants"][0]["invoices"][0]["paid_minor"], 60)
        self.assertEqual(conn.rollbacks, 1)
        self.assertEqual(conn.cur.calls[0], ("BEGIN READ ONLY", None))

    def test_context_set_before_any_tenant_query(self):
        conn = FakeConnection()
        extract(conn, TENANTS)
        calls = conn.cur.calls
        context_indices = [i for i, (sql, _) in enumerate(calls) if "set_config(" in sql]
        tenant_indices = [i for i, (sql, _) in enumerate(calls) if "FROM tenants WHERE" in sql]
        self.assertEqual(len(context_indices), 2)
        self.assertEqual(len(tenant_indices), 2)
        self.assertTrue(all(c < t for c, t in zip(context_indices, tenant_indices)))
        self.assertEqual([calls[i][1][0] for i in context_indices],
                         [TENANTS["school-a"], TENANTS["school-b"]])

    def test_no_interpolated_student_ids_or_write_sql(self):
        conn = FakeConnection()
        extract(conn, TENANTS)
        calls = conn.cur.calls
        self.assertTrue(all(not any(word in sql.upper() for word in
            ("INSERT INTO", "UPDATE ", "DELETE FROM", "DROP TABLE", "TRUNCATE"))
            for sql, _ in calls))
        self.assertTrue(any("tenant_id::text = %s" in sql for sql, _ in calls))

    def test_foreign_student_visibility_aborts_and_rolls_back(self):
        conn = FakeConnection(foreign=1)
        with self.assertRaisesRegex(ValueError, "autre établissement"):
            extract(conn, TENANTS)
        self.assertEqual(conn.rollbacks, 1)

    def test_bypass_role_aborts_and_rolls_back(self):
        conn = FakeConnection(bypass=True)
        with self.assertRaisesRegex(ValueError, "NOBYPASSRLS"):
            extract(conn, TENANTS)
        self.assertEqual(conn.rollbacks, 1)

    def test_unknown_tenant_aborts_and_rolls_back(self):
        conn = FakeConnection(missing=True)
        with self.assertRaisesRegex(ValueError, "absent ou inaccessible"):
            extract(conn, TENANTS)
        self.assertEqual(conn.rollbacks, 1)


if __name__ == "__main__":
    unittest.main()
