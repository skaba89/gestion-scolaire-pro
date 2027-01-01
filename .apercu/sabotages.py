import subprocess, sys, xml.etree.ElementTree as ET
from pathlib import Path
B = Path(__file__).resolve().parents[1] / "backend"
S, E, P = "app/services/accounting_export.py", "app/api/v1/endpoints/finance/accounting_export.py", "app/services/public_page_versions.py"
CAS = [
 ("verrou retiré", S, 'db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"accounting-export:{tenant_id}"})', "pass"),
 ("paiement en attente compté", S, "AND p.status::text IN ('COMPLETED', 'REVERSED') AND", "AND p.status::text IN ('COMPLETED', 'REVERSED', 'PENDING') AND"),
 ("centimes arrondis", S, 'elif row["amount"] != row["amount"].to_integral_value():', "elif False:"),
 ("devise ignorée", S, 'elif row["currency"] != CURRENCY:', "elif False:"),
 ("annulation orpheline exportée", S, 'if not row["in_period"] and not row["recorded_done"]:', "if False:"),
 ("annulation à la mauvaise date", S, '"kind": "REVERSED", "day": row["reversed_day"]', '"kind": "REVERSED", "day": row["day"]'),
 ("annulation future exportée", S, ' and row["reversed_day"] <= day', ""),
 ("écriture d'annulation non inversée", S, "debit, credit = credit, debit", "pass"),
 ("déjà exporté ignoré", S, 'row["in_period"] and not row["recorded_done"]', 'row["in_period"]'),
 ("auteur approbateur", S, 'if status == "APPROVED" and str', 'if False and str'),
 ("lot figé modifiable", S, 'if batch.status != "PREPARED":', "if False:"),
 ("annulation sans libération", S, 'if status == "CANCELLED":', "if False:"),
 ("compte manquant accepté", S, "    if missing:", "    if False:"),
 ("anomalies muettes", S, 'return db.execute(_MISMATCHES, {"tid": tenant_id}).scalar()', "return 0"),
 ("filtre établissement retiré", E, "AccountingBatch.id == batch_id, AccountingBatch.tenant_id == tenant_id)", "AccountingBatch.id == batch_id)"),
 ("téléchargement sans approbation", E, 'if batch.status != "APPROVED":', "if False:"),
 ("date de départ modifiable", E, 'if before and before["start_date"]', 'if False and before["start_date"]'),
 ("droit de lecture suffisant", E, 'require_permission("payments:write")', 'require_permission("payments:read")'),
 ("option ignorée", E, "    if not app_settings.ACCOUNTING_EXPORT_ENABLED:\n        raise", "    if False:\n        raise"),
 ("réglage non protégé", P, ",\n                 ACCOUNTING_KEY}", "}"),
]
CAS += [(f"verrou retiré, essai {i}", *CAS[0][1:]) for i in range(2, 9)]
part, parts = map(int, sys.argv[1].split("/"))
def essais():
    return subprocess.run([sys.executable, "-m", "pytest", "tests/test_accounting_export.py", "tests/test_protected_settings.py", "-q", "-x", "--tb=line", "-p", "no:cacheprovider"], cwd=B, capture_output=True, text=True)
r = essais(); print(r.stdout[-300:]); assert r.returncode == 0
survit = 0
for nom, f, a, b in CAS[part-1::parts]:
    p = B / f; o = p.read_text(); assert a in o, nom
    try: p.write_text(o.replace(a, b)); r = essais()
    finally: p.write_text(o)
    ligne = next((x for x in r.stdout.splitlines() if x.startswith(("FAILED", "ERROR"))), r.stdout[-200:])
    print("détecté " if r.returncode == 1 else "SURVIT  ", nom, "|", ligne[:170], flush=True); survit += r.returncode != 1
sys.exit(survit)
