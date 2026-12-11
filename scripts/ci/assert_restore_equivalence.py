#!/usr/bin/env python3
"""Compare REAL source and restored PostgreSQL schema on disposable CI databases.

Read-only psql catalog queries. Never initiates backup, restore or any DDL.
Check table RLS flags/policies, columns, constraints, indexes and Alembic
versions; hash only schema metadata, no student data or secrets.
Usage: python scripts/ci/assert_restore_equivalence.py source_db restored_db
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

IDENT = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")
QUERIES = {
    "tables_rls": """SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'schema', n.nspname, 'table', c.relname, 'rls', c.relrowsecurity,
      'force', c.relforcerowsecurity) ORDER BY n.nspname, c.relname)::text, '[]')
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relkind IN ('r','p');""",
    # Preserve column order via ORDER BY but ignore numeric attnum gaps left by DROP COLUMN.
    "columns": """SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',table_name,'column',column_name,'type',data_type,
      'udt',udt_name,'nullable',is_nullable,'default',column_default)
      ORDER BY table_name,ordinal_position)::text,'[]')
      FROM information_schema.columns WHERE table_schema='public';""",
    "constraints": """SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',c.relname,'name',con.conname,'type',con.contype,
      'definition',pg_get_constraintdef(con.oid))
      ORDER BY c.relname,con.conname)::text,'[]')
      FROM pg_constraint con
      JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public';""",
    "indexes": """SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',tablename,'index',indexname,'definition',indexdef)
      ORDER BY tablename,indexname)::text,'[]')
      FROM pg_indexes WHERE schemaname='public';""",
    "policies": """SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',tablename,'name',policyname,'permissive',permissive,
      'roles',roles,'cmd',cmd,'qual',qual,'check',with_check)
      ORDER BY tablename,policyname)::text,'[]')
      FROM pg_policies WHERE schemaname='public';""",
    "migrations": """SELECT COALESCE(jsonb_agg(version_num ORDER BY version_num)::text,'[]')
      FROM alembic_version;""",
}


def snapshot(database: str) -> dict[str, str]:
    if not IDENT.fullmatch(database):
        raise ValueError("database must be a simple lower-case identifier")
    result = {}
    for kind, query in QUERIES.items():
        cmd = ["psql", "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1",
               "-d", database, "-c", query]
        proc = subprocess.run(cmd, check=True, capture_output=True, text=True,
                              timeout=45, env=os.environ.copy())
        value = proc.stdout.strip()
        # Guard: invalid or empty psql output is not evidence.
        parsed = json.loads(value)
        if not isinstance(parsed, list):
            raise ValueError(f"{kind}: expected JSON array from pg catalog")
        result[kind] = value
    # Count actual rows, never rely on pg_stat estimates.
    tables = json.loads(result["tables_rls"])
    counts = []
    for table in tables:
        name = table["table"]
        if not isinstance(name, str) or not name or chr(0) in name:
            raise ValueError("invalid table identifier")
        quoted = '"' + name.replace('"', '""') + '"'
        cmd = ["psql", "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1",
               "-d", database, "-c", f"SELECT count(*) FROM public.{quoted};"]
        proc = subprocess.run(cmd, check=True, capture_output=True, text=True,
                              timeout=45, env=os.environ.copy())
        value = proc.stdout.strip()
        if not value.isdigit():
            raise ValueError("invalid row-count result")
        counts.append({"table": name, "rows": int(value)})
    result["row_counts"] = json.dumps(counts, sort_keys=True)
    return result


def differences(source: dict[str, str], restored: dict[str, str]) -> dict[str, list[dict]]:
    """Expose up to five metadata identifiers/changed keys, never column values."""
    identities = {
        "columns": ("table", "column"),
        "constraints": ("table", "name"),
        "indexes": ("table", "index"),
    }
    out = {}
    for section, keys in identities.items():
        left = json.loads(source.get(section, "[]"))
        right = json.loads(restored.get(section, "[]"))
        if not isinstance(left, list) or not isinstance(right, list):
            continue
        def keyed(rows):
            return {tuple(str(row.get(k, "")) for k in keys): row
                    for row in rows if isinstance(row, dict)}
        a, b = keyed(left), keyed(right)
        changed = []
        for identity in sorted(set(a) | set(b)):
            x, y = a.get(identity), b.get(identity)
            if x == y:
                continue
            changed.append({
                "object": list(identity),
                "source_present": x is not None,
                "restore_present": y is not None,
                "changed_fields": sorted(
                    k for k in set(x or {}) | set(y or {})
                    if (x or {}).get(k) != (y or {}).get(k)
                ),
                "definition_from_source": str((x or {}).get("definition", ""))[:1000],
                "definition_from_restore": str((y or {}).get("definition", ""))[:1000],
            })
            if len(changed) == 5:
                break
        out[section] = changed
    return out


# PostgreSQL may re-deparse varchar[] -> text[] casts after pg_restore.
# Canonicalize ONLY these two exact verified forms. Never discard arbitrary
# SQL, CHECK predicates, index WHERE conditions or elements/order of arrays.
_ARRAY_SOURCE = re.compile(
    r"\(\(ARRAY\[(?P<values>(?:'(?:[^']|'')*'::character varying(?:, )?)+)\]\)::text\[\]\)"
)
_ARRAY_RESTORE = re.compile(
    r"ARRAY\[(?P<values>(?:\('(?:[^']|'')*'::character varying\)::text(?:, )?)+)\]"
)
_ARRAY_LITERALS = re.compile(r"'(?:[^']|'')*'")


def canonical_definition(definition: str) -> str:
    def replacement(match: re.Match[str]) -> str:
        # Patterns only match literal varchar elements. Preserve their order
        # and exact SQL literal spelling, including doubled quotes.
        return "ARRAY_TEXT[" + ",".join(_ARRAY_LITERALS.findall(match.group("values"))) + "]"
    return _ARRAY_RESTORE.sub(replacement, _ARRAY_SOURCE.sub(
        lambda match: "(" + replacement(match) + ")", definition))


def normalized_section(section: str, raw: str) -> object:
    parsed = json.loads(raw)
    if section not in ("constraints", "indexes"):
        return parsed
    for item in parsed:
        if isinstance(item, dict) and isinstance(item.get("definition"), str):
            item["definition"] = canonical_definition(item["definition"])
    return parsed


def compare(source: dict[str, str], restored: dict[str, str]) -> dict:
    mismatches = [k for k in (*QUERIES, "row_counts")
                  if normalized_section(k, source.get(k, "[]")) != normalized_section(k, restored.get(k, "[]"))]
    tables = json.loads(source.get("tables_rls", "[]"))
    versions = json.loads(source.get("migrations", "[]"))
    policies = json.loads(source.get("policies", "[]"))
    reasons = []
    if not tables or not versions or not policies:
        reasons.append("empty schema, migration chain or RLS policies")
    if not any(t["rls"] for t in tables):
        reasons.append("no RLS-enabled table")
    return {
        "decision": "PASS_SCHEMA_RESTORE" if not mismatches and not reasons else "NO_GO",
        "different_sections": mismatches, "reasons": reasons,
        "difference_diagnostics": differences(source, restored) if mismatches else {},
        "table_count": len(tables), "policy_count": len(policies),
        "migration_count": len(versions),
        "schema_digest": hashlib.sha256(
            json.dumps(source, sort_keys=True).encode()).hexdigest(),
        "scope": "Catalog + exact table row counts + Alembic; NOT financial amount reconciliation or RTO/RPO",
    }


def main(args: list[str]) -> int:
    if args == ["--self-test"]:
        fixtures = {k: "[]" for k in QUERIES}
        fixtures.update({
            "tables_rls": '[{"table":"students","rls":true,"force":true}]',
            "policies": '[{"table":"students","name":"tenant_policy"}]',
            "migrations": '["20261210_0001"]',
        })
        assert compare(fixtures, fixtures)["decision"] == "PASS_SCHEMA_RESTORE"
        changed = dict(fixtures)
        changed["policies"] = '[]'
        assert "policies" in compare(fixtures, changed)["different_sections"]
        assert compare({k: "[]" for k in QUERIES}, fixtures)["decision"] == "NO_GO"
        fixtures["row_counts"] = '[{"table":"students","rows":2}]'
        assert compare(fixtures, fixtures)["decision"] == "PASS_SCHEMA_RESTORE"
        changed_counts = dict(fixtures)
        changed_counts["row_counts"] = '[{"table":"students","rows":1}]'
        assert "row_counts" in compare(fixtures, changed_counts)["different_sections"]
        source_check = "CHECK (((severity)::text = ANY ((ARRAY['low'::character varying, 'high'::character varying])::text[])))"
        restored_check = "CHECK (((severity)::text = ANY (ARRAY[('low'::character varying)::text, ('high'::character varying)::text])))"
        assert canonical_definition(source_check) == canonical_definition(restored_check)
        assert canonical_definition(source_check) != canonical_definition(
            restored_check.replace("'high'", "'critical'"))
        assert canonical_definition("CHECK (severity > 0)") != canonical_definition(
            "CHECK (severity > 1)")
        assert canonical_definition(source_check + " AND tenant_id IS NOT NULL") != canonical_definition(restored_check)
        fixtures["constraints"] = json.dumps([{"table": "a", "name": "check", "definition": source_check}])
        equivalent = dict(fixtures)
        equivalent["constraints"] = json.dumps([{"table": "a", "name": "check", "definition": restored_check}])
        assert compare(fixtures, equivalent)["decision"] == "PASS_SCHEMA_RESTORE"
        invalid = dict(equivalent)
        invalid["constraints"] = json.dumps([{"table": "a", "name": "check",
                                               "definition": restored_check.replace("'high'", "'critical'")}])
        assert "constraints" in compare(fixtures, invalid)["different_sections"]
        print("11/11 restore comparison self-tests passed")
        return 0
    if len(args) != 2 or args[0] == args[1]:
        print("Usage: assert_restore_equivalence.py source_db restored_db",
              file=sys.stderr)
        return 2
    try:
        source, restored = (snapshot(db) for db in args)
        result = compare(source, restored)
    except (ValueError, KeyError, json.JSONDecodeError,
            subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"decision": "ERROR", "reason": type(exc).__name__}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["decision"] == "PASS_SCHEMA_RESTORE" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
