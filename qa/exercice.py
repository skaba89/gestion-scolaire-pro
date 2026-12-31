"""#677 : perte totale d'un serveur puis reprise sur un serveur neuf, avec les scripts réels. Données fictives."""
import hashlib, json, os, re, secrets, shutil, subprocess, sys, time, traceback, uuid
from pathlib import Path
import pyotp, requests

SRC = Path(sys.argv[1]); BASE = Path("/srv/gsp"); BASE.mkdir(parents=True, exist_ok=True)
A, B, COFFRE = BASE / "serveur-a", BASE / "serveur-b", Path("/srv/coffre")
WEB = "http://127.0.0.1:3000"
lignes, echecs, T = [], 0, {}

def note(txt): print(txt, flush=True); lignes.append(txt)
def ok(nom, cond, detail=""):
    global echecs
    echecs += not cond
    note(f"- {'✅' if cond else '❌'} {nom}{' — ' + str(detail) if detail != '' else ''}")
    return cond
def sh(cmd, check=True, **k):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), executable="/bin/bash" if isinstance(cmd, str) else None,
                       capture_output=True, **k)
    if check and p.returncode:
        raise RuntimeError(f"code {p.returncode} : {str(cmd)[:160]}\n{p.stdout.decode(errors='replace')[-800:]}\n{p.stderr.decode(errors='replace')[-1500:]}")
    return p
def dc(d, args, **k):
    port = "" if "exec" in args.split()[0:1] else f" -f {BASE}/port.yml"
    return sh(f"docker compose --project-directory {d} --env-file {d}/.env.docker -f {d}/docker-compose.yml "
              f"-f {d}/deploy/vps/docker-compose.vps.yml{port} {args}", **k)
def sql(d, q, db="schoolflow", check=True):
    return dc(d, f"exec -T postgres psql -X -v ON_ERROR_STOP=1 -U schoolflow -d {db} -At", input=q.encode(), check=check).stdout.decode().strip()

EMPREINTE = """SELECT format('SELECT %L, count(*), md5(coalesce(string_agg(md5(t::text), '''' ORDER BY md5(t::text)), '''')) FROM public.%I t;', tablename, tablename)
FROM pg_tables WHERE schemaname='public' ORDER BY tablename \\gexec
"""
DROITS = """SELECT c.relname || '|' || p || '|' || has_table_privilege('schoolflow_app', c.oid, p)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
WHERE n.nspname='public' AND c.relkind='r' ORDER BY 1;"""
def tables(d): return {l.split("|")[0]: l.split("|")[1:] for l in sql(d, EMPREINTE).splitlines() if "|" in l}
def sequences(d): return sql(d, "SELECT sequencename, last_value FROM pg_sequences WHERE schemaname='public' ORDER BY 1;")
FIN = """SELECT t.slug, (SELECT count(*) FROM invoices i WHERE i.tenant_id=t.id), (SELECT coalesce(sum(total_amount),0) FROM invoices i WHERE i.tenant_id=t.id),
(SELECT coalesce(sum(paid_amount),0) FROM invoices i WHERE i.tenant_id=t.id), (SELECT count(*) FROM payments p WHERE p.tenant_id=t.id),
(SELECT coalesce(sum(amount),0) FROM payments p WHERE p.tenant_id=t.id AND status='COMPLETED') FROM tenants t ORDER BY 1;"""

# psql de l'hôte -> conteneur, pour réutiliser scripts/ci/assert_restore_equivalence.py tel quel
def catalogue(d):
    w = BASE / "bin"; w.mkdir(exist_ok=True)
    (w / "psql").write_text(f'#!/bin/bash\nexec docker compose --project-directory {d} --env-file {d}/.env.docker -f {d}/docker-compose.yml '
                            f'-f {d}/deploy/vps/docker-compose.vps.yml exec -T postgres psql -U schoolflow "$@" </dev/null\n')
    (w / "psql").chmod(0o755)
    os.environ["PATH"] = f"{w}:" + os.environ["PATH"].replace(f"{w}:", "")
    sys.path.insert(0, str(SRC / "scripts/ci"))
    import assert_restore_equivalence as eq
    return eq, eq.snapshot("schoolflow")

def login(compte):
    r = requests.post(f"{WEB}/api/v1/auth/login/", data={"username": compte["email"], "password": compte["mot_de_passe"]}, timeout=30)
    r.raise_for_status(); j = r.json()
    if j.get("mfa_required"):
        r = requests.post(f"{WEB}/api/v1/mfa/login/verify/", json={"mfa_token": j["mfa_token"], "code": pyotp.TOTP(compte["cle_double_authentification"]).now()}, timeout=30)
        r.raise_for_status(); j = r.json()
    return {"Authorization": "Bearer " + j["access_token"]}
def sante():
    return requests.get(f"{WEB}/api/health/ready", timeout=20)
def attendre_web():
    for _ in range(60):
        try:
            if sante().status_code == 200: return
        except requests.RequestException: pass
        time.sleep(2)
    raise RuntimeError("API non prête")
def lire_document(h, key):
    r = requests.get(f"{WEB}/api/v1/storage/presigned-url/{key}", headers=h, timeout=30)
    if r.status_code != 200: return r.status_code, None
    f = requests.get(WEB + r.json()["url"], timeout=60)
    return f.status_code, hashlib.sha256(f.content).hexdigest()
def images(d):
    for s, i in (("api", "api"), ("worker", "api"), ("frontend", "front")):
        sh(f"docker tag gsp-{i}:essai {d.name}-{s}:latest")
def role(d, mdp):
    dc(d, f"exec -T postgres psql -X -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow -v admin_role_name=schoolflow -v app_role_password={mdp}",
       input=(d / "infra/azure/sql/create_app_role.sql").read_bytes())

def main():
    # ── Serveur A ──
    note("## 1. Serveur A : production fictive")
    (BASE / "port.yml").write_text('services:\n  frontend:\n    ports: !override ["127.0.0.1:3000:80"]\n')
    sh("docker network create edge"); sh(f"git config --global --add safe.directory '*'"); sh(f"git clone -q {SRC} {A}")
    pg, app, redis = (secrets.token_hex(16) for _ in range(3))
    env = (SRC / ".env.docker.example").read_text()
    env = re.sub(r"(?m)^(DATABASE_URL\w*)=.*$", rf"\1=postgresql+psycopg://schoolflow_app:{app}@postgres:5432/schoolflow", env)
    env = env.replace("CHANGE_ME_strong_password_here", pg).replace("CHANGE_ME_redis_password_here", redis)
    env = re.sub(r"CHANGE_ME\w*", lambda m: secrets.token_hex(32), env)
    env = env.replace("ENFORCE_MFA=false", "ENFORCE_MFA=true")
    env = env.replace("DSIG_AI_SYNTHETIC_DATA=\n", "")  # défaut constaté au 1er essai : valeur vide = API qui ne démarre pas
    note("- ℹ️ Modèle .env.docker.example : ligne DSIG_AI_SYNTHETIC_DATA vide retirée (elle empêche le démarrage)")
    env += f"\nVPS_DOMAIN=essai.example\nDATABASE_URL_MIGRATIONS=postgresql+psycopg://schoolflow:{pg}@postgres:5432/schoolflow\n"
    coffre_env = BASE / "copie-hors-serveur.env"; coffre_env.write_text(env)
    shutil.copy(coffre_env, A / ".env.docker"); images(A)
    dc(A, "up -d --wait postgres redis minio"); role(A, app)
    dc(A, "run --rm --no-deps -T api alembic upgrade head")
    (BASE / "comptes").mkdir(); os.chown(BASE / "comptes", 1000, 1000)
    p = dc(A, f"run --rm --no-deps -T -v {BASE}/comptes:/comptes -e DEMO_SEED_ALLOW=1 -e DEMO_CREDENTIALS_FILE=/comptes/c.json "
              f"-e DATABASE_URL=postgresql+psycopg://schoolflow:{pg}@postgres:5432/schoolflow -e DATABASE_URL_SYNC=postgresql+psycopg://schoolflow:{pg}@postgres:5432/schoolflow "
              "api python -m scripts.seed_demo_presentation")
    note("- " + p.stdout.decode().strip().splitlines()[-1].split(". Comptes")[0])
    dc(A, "up -d --wait"); attendre_web()
    ok("Serveur A en service, RLS active", sante().json().get("status") == "healthy")
    comptes = json.loads((BASE / "comptes/c.json").read_text())["etablissements"]
    e1, e2 = comptes[0]["comptes"], comptes[1]["comptes"]
    docs = {}
    png = b"\x89PNG\r\n\x1a\n" + bytes.fromhex("0000000d49484452000000010000000108060000001f15c489")
    for i, e in enumerate((e1, e2)):
        h = login(e["secretariat"])
        for nom, data in (("acte.pdf", b"%PDF-1.4\n" + secrets.token_bytes(2_500_000)), ("photo.png", png + secrets.token_bytes(40_000)),
                          ("note élève.txt", f"Document fictif de l'école {i}\n".encode() * 50)):
            r = requests.post(f"{WEB}/api/v1/storage/upload/", headers=h, files={"file": (nom, data)}, timeout=60)
            if r.status_code != 200: raise RuntimeError(f"envoi {nom} : {r.status_code} {r.text[:200]}")
            docs[r.json()["key"]] = (i, hashlib.sha256(data).hexdigest())
    ok("Documents envoyés par l'application, dans MinIO", len(docs) == 6, f"{len(docs)} fichiers, 2 écoles")
    hc = login(e1["comptable"])
    def factures(h, st): return requests.get(f"{WEB}/api/v1/payments/invoices/", headers=h, params={"status": st, "page_size": 100}, timeout=30).json()["items"]
    fact = factures(hc, "PENDING")
    r = requests.post(f"{WEB}/api/v1/payments/register/", headers=hc, json={"invoice_id": fact[0]["id"], "amount": 50000, "method": "CASH"}, timeout=30)
    ok("Encaissement fictif enregistré", r.status_code == 201, r.status_code)

    # ── Sauvegarde ──
    note("\n## 2. Sauvegarde par les scripts de production")
    off = A / "deploy/vps/scripts/sauvegarde-distante.sh"
    mdps = [sh(["rclone", "obscure", secrets.token_hex(16)]).stdout.decode().strip() for _ in range(2)]
    COFFRE.mkdir()
    sh("rclone config create distant local")
    sh(["rclone", "config", "create", "distant-crypt", "crypt", f"remote=distant:{COFFRE}", f"password={mdps[0]}", f"password2={mdps[1]}", "--no-obscure"])
    dc(A, "exec -T db-backup /backup.sh")
    # Panne simulée : API arrêtée, l'archive des documents est impossible
    dc(A, "stop api"); p = sh([str(off)], check=False)
    fin = Path("/var/log/schoolflow-offsite.log").read_text().strip().splitlines()[-1]
    reste = list((A / "infra/backups/documents").glob("*"))
    ok("Panne pendant la sauvegarde : signalée, aucune archive partielle gardée", p.returncode != 0 and "ÉCHEC" in fin and not reste)
    dc(A, "up -d --wait api"); attendre_web()
    # L'état de référence encadre la sauvegarde
    avant = tables(A); t0 = time.time(); dc(A, "exec -T db-backup /backup.sh"); T["dump"] = time.time() - t0; apres = tables(A)
    t0 = time.time(); p = sh([str(off)], check=False); T["distante"] = time.time() - t0
    log = Path("/var/log/schoolflow-offsite.log").read_text()
    if not ok("Copie distante chiffrée (base et documents)", p.returncode == 0, f"{T['distante']:.0f} s"): note("```\n" + log[-1500:] + "\n```")
    fs = [f for f in COFFRE.rglob("*") if f.is_file()]
    clair = [f for f in fs if "schoolflow-2" in str(f) or "documents" in str(f) or b"Document fictif" in f.read_bytes()]
    ok("Coffre distant illisible sans la clé", fs and not clair, f"{len(fs)} objets")
    mouvantes = [t for t in avant if avant[t] != apres.get(t)]
    note(f"- Tables modifiées pendant la sauvegarde (exclues de la comparaison exacte) : {', '.join(mouvantes) or 'aucune'}")
    ref = dict(seq=sequences(A), fin=sql(A, FIN), droits=sql(A, DROITS), roles=sql(A, "SELECT rolname,rolsuper,rolbypassrls FROM pg_roles WHERE rolname='schoolflow_app'"))
    eq, cat_a = catalogue(A)
    env_ex = {**os.environ, "RESTORE_DRILL_REPORT_DIR": str(BASE / "rapports")}
    ex = A / "deploy/vps/scripts/exercice-restauration.sh"
    p = sh([str(ex), "--comparer-prod"], check=False, env=env_ex)
    rap = p.stdout.decode()
    ok("Exercice de restauration officiel (depuis le coffre)", p.returncode == 0, f"{rap.count('| ✅ |')} contrôles réussis, {rap.count('| ❌ |')} échec")
    if p.returncode: note("```\n" + rap[-3000:] + p.stderr.decode()[-600:] + "\n```")
    # Saisies faites après la sauvegarde : elles doivent être perdues, pas à moitié présentes
    r = requests.post(f"{WEB}/api/v1/payments/register/", headers=hc, json={"invoice_id": fact[1]["id"], "amount": 77000, "method": "CASH"}, timeout=30)
    tardif_doc = requests.post(f"{WEB}/api/v1/storage/upload/", headers=login(e1["secretariat"]), files={"file": ("tardif.txt", b"apres la sauvegarde")}, timeout=30).json()["key"]
    ok("Saisies tardives faites après la sauvegarde", r.status_code == 201)

    # ── Perte totale ──
    note("\n## 3. Perte totale du serveur A, reprise sur le serveur B")
    dc(A, "down -v --remove-orphans"); shutil.rmtree(A)
    ok("Serveur A détruit", not sh("docker volume ls -q | grep serveur-a", check=False).stdout)
    t_reprise = time.time()
    sh(f"git clone -q {SRC} {B}"); shutil.copy(coffre_env, B / ".env.docker"); os.chmod(B / ".env.docker", 0o600)
    dc(B, "up -d --wait postgres redis minio")
    rec = BASE / "recupere"; rec.mkdir()
    sh(f"rclone copy distant-crypt:daily {rec} --exclude '*latest*' && rclone copy distant-crypt:documents {rec}")
    dump, tar = next(rec.glob("schoolflow-*.sql.gz")), next(rec.glob("documents-*.tar"))

    # Témoin : la procédure écrite prise dans l'ordre du README (base, PUIS rôle), dans un PostgreSQL à part
    sh("docker run -d --name lettre --network none -e POSTGRES_USER=schoolflow -e POSTGRES_DB=schoolflow -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine")
    for _ in range(60):
        if b"init process complete" in (lambda q: q.stdout + q.stderr)(sh("docker logs lettre", check=False)) and not sh("docker exec lettre pg_isready -U schoolflow", check=False).returncode: break
        time.sleep(1)
    p = sh(f"zcat {dump} | docker exec -i lettre psql -X -q -U schoolflow -d schoolflow", check=False)
    err_l = [l for l in p.stderr.decode().splitlines() if "ERROR" in l]
    sh(f"docker exec -i lettre psql -X -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow -v admin_role_name=schoolflow -v app_role_password=x < {B}/infra/azure/sql/create_app_role.sql")
    dl = sh("docker exec -i lettre psql -X -U schoolflow -d schoolflow -At", input=DROITS.encode()).stdout.decode().strip()
    ecarts = sorted(set(dl.splitlines()) - set(ref["droits"].splitlines()))
    note(f"- ℹ️ Ordre du README pris à la lettre (base puis rôle) : {len(err_l)} erreurs SQL, {len(ecarts)} droits différents de l'original : {', '.join(ecarts[:12]) or 'aucun'}")
    sh("docker rm -f -v lettre")

    # Ordre recommandé par l'avertissement : rôle, puis base en arrêt sur erreur
    role(B, app); t0 = time.time()
    p = sh(f"set -o pipefail; zcat {dump} | docker compose --project-directory {B} --env-file {B}/.env.docker -f {B}/docker-compose.yml -f {B}/deploy/vps/docker-compose.vps.yml "
           "exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow", check=False)
    T["base"] = time.time() - t0
    if not ok("Base restaurée sans erreur", p.returncode == 0, f"{T['base']:.0f} s"): note("```\n" + p.stderr.decode()[-800:] + "\n```")
    b = tables(B)
    diff = [t for t in sorted(set(apres) | set(b)) if t not in mouvantes and apres.get(t) != b.get(t)]
    ok("Contenu identique, ligne par ligne", not diff, f"{len(b)} tables, {sum(int(v[0]) for v in b.values())} lignes" + (f", écarts : {diff}" if diff else ""))
    ok("Compteurs (séquences) identiques", sequences(B) == ref["seq"])
    ok("Montants factures et paiements par école identiques", sql(B, FIN) == ref["fin"], f"{len(ref['fin'].splitlines())} écoles")
    d_b = sql(B, DROITS); e = sorted(set(d_b.splitlines()) ^ set(ref["droits"].splitlines()))
    ok("Droits du rôle applicatif identiques", not e, e[:12] or "")
    ok("Rôle applicatif toujours restreint", sql(B, "SELECT rolname,rolsuper,rolbypassrls FROM pg_roles WHERE rolname='schoolflow_app'") == ref["roles"] == "schoolflow_app|f|f")
    eq, cat_b = catalogue(B); c = eq.compare(cat_a, cat_b)
    ok("Structure, contraintes, index, règles RLS, version", c["decision"].startswith("PASS"), f"{c['table_count']} tables, {c['policy_count']} règles RLS" if c["decision"].startswith("PASS") else json.dumps(c)[:900])
    ok("Témoin : une seule ligne modifiée est bien détectée", (lambda: (sql(B, "BEGIN; UPDATE invoices SET paid_amount=paid_amount+1 WHERE id=(SELECT id FROM invoices LIMIT 1); COMMIT;"), tables(B)["invoices"] != b["invoices"])[1])())
    # remise en état : la restauration est rejouée depuis zéro
    sql(B, "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"); role(B, app)
    sh(f"set -o pipefail; zcat {dump} | docker compose --project-directory {B} --env-file {B}/.env.docker -f {B}/docker-compose.yml -f {B}/deploy/vps/docker-compose.vps.yml exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow")
    ok("Seconde restauration identique", tables(B) == b)

    images(B)
    cmd_doc = "exec -T api python -m scripts.documents_archive restore"
    p = dc(B, cmd_doc, input=tar.read_bytes(), check=False)
    note(f"- ℹ️ Documents restaurés au moment indiqué par le README (étape 5, API pas encore lancée) : {'possible' if p.returncode == 0 else 'IMPOSSIBLE — ' + p.stderr.decode().strip()[-120:]}")
    dc(B, "run --rm --no-deps -T api alembic upgrade head"); dc(B, "up -d --wait"); attendre_web()
    # Archives abîmées d'abord : rien ne doit être écrit
    data = tar.read_bytes(); i = data.find(b"Document fictif"); mauvais = data[:i] + b"X" + data[i + 1:]
    for nom, d in (("altérée", mauvais), ("tronquée", data[: len(data) // 2])):
        p = dc(B, cmd_doc, input=d, check=False)
        vide = dc(B, "exec -T api python -m scripts.documents_archive export", check=False).stderr.decode()
        ok(f"Archive de documents {nom} : refusée, rien d'écrit", p.returncode == 1 and "Refus" in p.stderr.decode() and not re.search(r"\b[1-9]\d* fichier\(s\) sauveg", vide), p.stderr.decode().strip()[-110:])
    t0 = time.time(); p = dc(B, cmd_doc, input=data, check=False); T["documents"] = time.time() - t0
    ok("Documents restaurés", p.returncode == 0, p.stderr.decode().strip()[-90:])
    h1 = login(e1["secretariat"]); T["reprise"] = time.time() - t_reprise
    p = dc(B, cmd_doc, input=data, check=False); ok("Seconde restauration par-dessus : refusée, rien d'écrasé", p.returncode == 1)

    note("\n## 4. L'application sur le serveur B")
    s = sante().json(); ok("Santé de l'API", s.get("status") == "healthy", s.get("release_sha"))
    p = dc(B, "exec -T worker python -m arq --check app.workers.tasks.WorkerSettings", check=False); ok("Worker actif", p.returncode == 0)
    ok("Page d'accueil servie", "<div id=\"root\"" in requests.get(WEB, timeout=20).text)
    h2 = login(e2["secretariat"]); ok("Connexion avec les anciens mots de passe, deux écoles", True)
    login(e1["admin"]); ok("Connexion d'un administrateur avec double authentification", "cle_double_authentification" in e1["admin"])
    res = {k: lire_document((h1, h2)[i], k) for k, (i, _) in docs.items()}
    ok("Chaque document relu par son école, empreinte identique", all(res[k] == (200, d) for k, (_, d) in docs.items()), f"{sum(res[k] == (200, d) for k, (_, d) in docs.items())}/6")
    ref_croise = [lire_document((h2, h1)[i], k)[0] for k, (i, _) in list(docs.items())[2:4]]
    ok("Document d'une autre école refusé", ref_croise == [403, 403], ref_croise)
    k = next(iter(docs)); ok("Document sans autorisation signée refusé", requests.get(f"{WEB}/minio-proxy/schoolflow/{k}", timeout=20).status_code == 403)
    hc = login(e1["comptable"]); hc2 = login(e2["comptable"])
    ids1 = {f["id"] for f in factures(hc, "PENDING")}; ids2 = {f["id"] for f in factures(hc2, "PENDING")}
    ok("Factures séparées entre écoles", ids1 and ids2 and not ids1 & ids2)
    ok("Facture d'une autre école refusée à l'encaissement", (r := requests.post(f"{WEB}/api/v1/payments/register/", headers=hc2, json={"invoice_id": fact[1]["id"], "amount": 1000, "method": "CASH"}, timeout=30)).status_code == 404, r.status_code)
    ok("Saisies tardives absentes et sans trace partielle", sql(B, f"SELECT paid_amount::int FROM invoices WHERE id='{uuid.UUID(fact[1]['id'])}'") == "0"
       and sql(B, "SELECT count(*) FROM payments WHERE amount=77000") == "0" and lire_document(h1, tardif_doc)[0] == 404)
    r = requests.post(f"{WEB}/api/v1/payments/register/", headers=hc, json={"invoice_id": fact[1]["id"], "amount": 60000, "method": "CASH"}, timeout=30)
    dbl = sql(B, "SELECT count(*) FROM (SELECT tenant_id, reference FROM payments GROUP BY 1,2 HAVING count(*)>1) x")
    ok("Nouvel encaissement après reprise, numéro de reçu sans doublon", r.status_code == 201 and dbl == "0", r.status_code)
    r = requests.post(f"{WEB}/api/v1/storage/upload/", headers=h1, files={"file": ("nouveau.txt", b"apres reprise")}, timeout=30)
    ok("Nouveau document après reprise", r.status_code == 200 and lire_document(h1, r.json()["key"])[0] == 200)
    p = sh([str(B / "deploy/vps/scripts/sauvegarde-distante.sh")], check=False)
    note(f"- ℹ️ Première sauvegarde du serveur B le même jour : {'réussie' if p.returncode == 0 else 'ÉCHEC — ' + ' '.join(Path('/var/log/schoolflow-offsite.log').read_text().strip().splitlines()[-4:])[-400:]}")
    logs = dc(B, "logs --no-color api worker").stdout.decode()
    err = [l for l in logs.splitlines() if re.search(r"\bERROR\b|Traceback", l)]
    ok("Journaux API et worker sans erreur", not err, "; ".join(x[-160:] for x in err[:4]))

    note("\n## 5. Archive de base abîmée")
    loc = BASE / "abime"; loc.mkdir(); (loc / "schoolflow-20270101.sql.gz").write_bytes(dump.read_bytes()[:-5000])
    p = sh([str(B / "deploy/vps/scripts/exercice-restauration.sh"), "--source", "local"], check=False, env={**env_ex, "RESTORE_DRILL_LOCAL_DIR": str(loc)})
    ok("Dump tronqué : l'exercice officiel échoue", p.returncode != 0 and "RÉUSSI" not in p.stdout.decode())

    note("\n## Mesures")
    for k, l in (("dump", "Dump de la base"), ("distante", "Copie distante"), ("base", "Restauration de la base"), ("documents", "Restauration des documents"),
                 ("reprise", "Reprise complète, du clone à la première connexion (images déjà présentes, contrôles compris)")):
        note(f"- {l} : {T.get(k, -1):.0f} s")
    note(f"- Archive de base {dump.stat().st_size // 1024} Kio, documents {tar.stat().st_size // 1024} Kio")

try:
    note("# Exercice de reprise complète (#677)\n")
    main()
except Exception as ex:
    echecs += 1; note(f"\n❌ INTERROMPU : {ex}"); traceback.print_exc()
note(f"\n**{'RÉUSSI' if not echecs else f'{echecs} ÉCHEC(S)'}**")
Path("/srv/bilan.md").write_text("\n".join(lignes))
sys.exit(bool(echecs))
