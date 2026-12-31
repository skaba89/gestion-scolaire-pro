"""#677 : charge par parcours (outil du dépôt) puis mélange réaliste, sur machine isolée. Données fictives."""
import json, random, shutil, sys, threading, time, traceback, urllib.parse
from pathlib import Path
from commun import BASE, REG, Pile, bilan, fin, note, ok, sh
SRC, SHA, WORKERS, PALIERS = Path(sys.argv[1]), sys.argv[2], sys.argv[3], [10, 25, 50, 100]
sys.path.insert(0, str(SRC / "scripts/qualification")); import run_rec_business_load as L
D = BASE / "serveur-a"; P = Pile(D, "http://127.0.0.1:18080", f" -f {BASE}/plus.yml")
PARC = [n for n in L.JOURNEYS if n != "admissions_over_quota"]  # la graine n'a pas d'école au-dessus de son quota
POIDS = {"parent_access": 40, "student_records": 20, "grades_attendance": 20, "manual_billing": 10, "admissions": 5, "exports_dashboards": 5}
def main():
    note(f"# Essai de charge (#677) avec correction — {SHA[:8]}, {WORKERS} processus API\n")
    sh(f"docker network create edge; git clone -q {SRC} {D}")
    (BASE / "plus.yml").write_text('services:\n  frontend:\n    ports: !override ["127.0.0.1:18080:80"]\n  postgres:\n    command: postgres -c shared_buffers=256MB -c effective_cache_size=1GB -c work_mem=4MB -c maintenance_work_mem=128MB -c max_connections=100 -c shared_preload_libraries=pg_stat_statements\n')
    P.env(D / ".env.docker.example", ENFORCE_MFA="false", WORKERS=WORKERS, LOG_LEVEL="WARNING")
    for s, i in (("api", "api"), ("worker", "api"), ("frontend", "frontend")): sh(f"docker pull -q {REG}-{i}:{SHA} && docker tag {REG}-{i}:{SHA} serveur-a-{s}:latest")
    # Version à l'essai : image publiée + le seul fichier corrigé
    (BASE / "img").mkdir(); shutil.copy(SRC / "qa/database.py", BASE / "img/database.py")
    (BASE / "img/Dockerfile").write_text(f"FROM {REG}-api:{SHA}\nCOPY --chmod=644 database.py /app/app/core/database.py\n")
    sh(f"docker build -q -t serveur-a-api:latest -t serveur-a-worker:latest {BASE}/img")
    P.dc("up -d --wait postgres redis minio"); P.role(); P.dc("run --rm --no-deps -T api alembic upgrade head"); etab = P.graine()
    P.sql("INSERT INTO attendance SELECT (jsonb_populate_record(a, jsonb_build_object('id',gen_random_uuid(),'date',a.date-50*k))).* FROM attendance a, generate_series(1,6) k; CREATE EXTENSION pg_stat_statements; ANALYZE;")
    note("- Après ajout d'historique : " + P.sql("SELECT (SELECT count(*) FROM students)||' élèves, '||(SELECT count(*) FROM grades)||' notes, '||(SELECT count(*) FROM attendance)||' présences, '||(SELECT count(*) FROM invoices)||' factures'"))
    P.dc("up -d --wait"); ok("Application en service", P.sante().get("status") == "healthy", P.sante().get("release_sha"))
    noms = {"admin": "admin", "secretary": "secretariat", "teacher": "enseignant", "parent": "parent", "accountant": "comptable", "director": "direction"}
    ids = dict(l.split("|") for l in P.sql("SELECT slug,id FROM tenants").splitlines())
    cred = {e: {"id": ids[etab[i]["slug"]], **{r: {"email": etab[i]["comptes"][f]["email"], "password": etab[i]["comptes"][f]["mot_de_passe"]} for r, f in noms.items()}} for e, i in (("uls", 0), ("witness", 1))}
    base = urllib.parse.urlsplit("http://127.0.0.1:18080/api/api/v1"); tokens = {}; frais = [0.0]
    def jetons():  # les jetons durent 30 minutes
        if time.time() - frais[0] < 1200: return
        for i, (e, r) in enumerate(sorted({L.JOURNEYS[n][:2] for n in PARC} | {("uls", "admin")})):
            tokens[(e, r)] = L.login(base, cred, e, r); time.sleep(2)
        frais[0] = time.time()
    jetons(); _, _, pl = L.Client(base, *tokens[("uls", "admin")]).call("GET", "/students/?limit=100")
    eleves = [s["id"] for s in (pl if isinstance(pl, list) else pl["items"])][:30]
    def melange(users, duree):
        ech, verrou, fin_t = [], threading.Lock(), time.monotonic() + duree
        def rec(x):
            with verrou: ech.append(x)
        roles = [n for n in PARC for _ in range(max(1, round(POIDS[n] * users / 100)))]; random.Random(7).shuffle(roles)
        def w(i, n):
            e, r, fn, (a, b) = L.JOURNEYS[n]; t = tokens[(e, r)]; vu = L.VU(L.Client(base, t[0], t[1], f"198.19.{i // 250}.{i % 250 + 1}"), eleves, rec)
            while time.monotonic() < fin_t: fn(vu); time.sleep(random.uniform(*((a, b) if a > 5 else (2, 5))))  # lecture d'écran : 2 à 5 s
        sm = L.HostSampler("serveur-a-"); sm.start(); att = []
        def activite():
            while time.monotonic() < fin_t:
                att.append(P.sql("SELECT count(*) FILTER (WHERE state='active')||'|'||count(*)||'|'||count(*) FILTER (WHERE wait_event_type='Lock') FROM pg_stat_activity WHERE usename='schoolflow_app'")); time.sleep(5)
        th = [threading.Thread(target=w, args=(i, n)) for i, n in enumerate(roles)] + [threading.Thread(target=activite)]
        [t.start() for t in th]; [t.join() for t in th]; h = sm.stop(); o = L.summarize(ech); v, why = L.verdict(o, L.empty_lists(ech), h)
        return dict(users=len(roles), o=o, v=v, why=why, h=h, rps=round(len(ech) / duree, 1), pg=max((tuple(map(int, a.split("|"))) for a in att), default=None),
                    pires=sorted(((L.summarize([x for x in ech if x["step"] == s])["p95_ms"], s) for s in {x["step"] for x in ech}), reverse=True)[:4])
    def ligne(nom, u, v, o, h, rps):
        c = h.get("containers", {}); cp = lambda k: next((f"{x['cpu_pct_max']:.0f}" for n, x in c.items() if n.startswith(k)), "?")
        note(f"| {nom} | {u} | {v} | {o['requests']} | {o['error_rate_pct']} | {o['p50_ms']} | {o['p95_ms']} | {o['p99_ms']} | {rps} | {h.get('host_cpu_pct_avg')} | {cp('api')} | {cp('postgres')} | {o['status']} |")
    ent = "| Parcours | Utilisateurs | Verdict | Requêtes | Erreurs % | p50 | p95 | p99 | req/s | CPU machine % | CPU API % (100 = 1 cœur) | CPU base % | Codes |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    melange(10, 20)  # échauffement, hors mesure
    note("\n## Mélange réaliste (tous les rôles à la fois, 2 à 5 s entre écrans)\n" + ent); pires = []
    for u in [50, 100, 200, 300]:
        jetons(); m = melange(u, 60); ligne("mélange", m["users"], m["v"], m["o"], m["h"], m["rps"]); pires.append(f"- {m['users']} : base (actives, ouvertes, en attente de verrou) {m['pg']} ; plus lents (p95) {m['pires']} {'; '.join(m['why'])}"); time.sleep(5)
    [note(x) for x in [""] + pires]
    note("\n## Par parcours, en rafale (0,2 à 0,6 s entre écrans, outil du dépôt)\n" + ent); P.sql("SELECT pg_stat_statements_reset()"); det = []
    for u in [50, 100]:
        for n in PARC:
            jetons(); r = L.run_journey(n, u, 25, base, tokens, eleves, "serveur-a-"); ligne(n, u, r["verdict"], r["overall"], r["host"], r["throughput_rps"])
            if u == 100: det.append(f"- {n} : " + ", ".join(f"{s} {v['p95_ms']} ms" for s, v in r["steps"].items()) + f" {'; '.join(r['reasons'])}")
            time.sleep(3)
    [note(x) for x in ["\nDétail à 100 (p95) :"] + det]
    note("\n## Requêtes SQL les plus coûteuses\n| Total s | Appels | Moyenne ms | Requête |\n|---|---|---|---|")
    for l in P.sql("SELECT round(total_exec_time/1000)::text||' | '||calls||' | '||round(mean_exec_time::numeric,1)||' | '||left(regexp_replace(replace(query,'|','/'),'\\s+',' ','g'),230) FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 12").splitlines(): note(f"| {l} |")
    note("\n## Intégrité après charge")
    q = lambda s: P.sql(s)
    ok("Soldes égaux aux encaissements", q("SELECT count(*) FROM invoices i LEFT JOIN (SELECT invoice_id, sum(amount) s FROM payments WHERE status='COMPLETED' GROUP BY 1) p ON p.invoice_id=i.id WHERE abs(coalesce(paid_amount,0)-coalesce(s,0))>0.01") == "0")
    ok("Aucun numéro de reçu en double", q("SELECT count(*) FROM (SELECT tenant_id,reference FROM payments GROUP BY 1,2 HAVING count(*)>1) x") == "0")
    ok("Aucun paiement rattaché à une autre école", q("SELECT count(*) FROM payments p JOIN invoices i ON i.id=p.invoice_id WHERE p.tenant_id<>i.tenant_id") == "0")
    time.sleep(15); ok("L'application est toujours saine", P.sante().get("status") == "healthy")
    logs = P.dc("logs --no-color api").stdout.decode(); note(f"- Journaux API : QueuePool {logs.count('QueuePool')}, WORKER TIMEOUT {logs.count('WORKER TIMEOUT')}, Traceback {logs.count('Traceback')}, SIGKILL {logs.count('SIGKILL')}")
    note("- Mémoire et arrêts : " + " ; ".join(sh("docker inspect -f '{{.Name}} OOM={{.State.OOMKilled}} relances={{.RestartCount}}' $(docker ps -aq)").stdout.decode().split("\n")))
try: main()
except BaseException as ex: bilan["echecs"] += 1; note(f"\n❌ INTERROMPU : {ex}"); traceback.print_exc()
fin()
