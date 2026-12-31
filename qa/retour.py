"""#677 : mises à jour puis retours arrière avec deploy.sh et images-rollback.sh, images réellement publiées."""
import hashlib, os, secrets, sys, threading, time, traceback
from pathlib import Path
from commun import BASE, REG, Pile, bilan, fin, note, ok, sh
SRC = Path(sys.argv[1]); V = sys.argv[2:5]; W = "https://essai.example"
D = BASE / "serveur-a"; P = Pile(D, W); sonde, stop = [], threading.Event()
def sonder():
    while not stop.is_set():
        t = time.time(); sonde.append((t, P.sante().get("status") == "healthy")); time.sleep(max(0, 1 - (time.time() - t)))
def coupure(t0):
    k = [t for t, v in sonde if t >= t0 and not v]; return f"site indisponible environ {len(k) and round(k[-1] - k[0] + 1)} s"
def pousser(sha): sh(f"git -C {SRC} push -q -f /srv/depot.git {sha}:refs/heads/main")
def deployer(sha):
    pousser(sha); t0 = time.time(); p = sh([str(D / "deploy/vps/deploy.sh")], check=False)
    ok(f"deploy.sh vers {sha[:8]}", p.returncode == 0 and P.sante().get("release_sha") == sha[:8], f"{time.time() - t0:.0f} s, {coupure(t0)}")
    if p.returncode: note("```\n" + (p.stdout + p.stderr).decode()[-2500:] + "\n```"); raise RuntimeError("déploiement en échec")
def main():
    note("# Essai de retour arrière (#677)\n"); os.environ["REQUESTS_CA_BUNDLE"] = "/etc/ssl/certs/ca-certificates.crt"; P.s.verify = "/etc/ssl/certs/ca-certificates.crt"
    sh("git config --global --add safe.directory '*'; docker network create edge; git init -q --bare -b main /srv/depot.git"); pousser(V[0])
    sh(f"git clone -q /srv/depot.git {D}"); P.env(SRC / ".env.docker.example", ENFORCE_MFA="false", VPS_DOMAIN="essai.example", WORKERS="4", BACKEND_CORS_ORIGINS=W, FRONTEND_URL=W)
    # Proxy TLS local, à la place du proxy commun du serveur
    (BASE / "Caddyfile").write_text("essai.example {\n tls internal\n reverse_proxy gsp-frontend:80\n}\n")
    sh(f"docker run -d --name proxy --network edge -p 127.0.0.1:443:443 -v {BASE}/Caddyfile:/etc/caddy/Caddyfile:ro caddy:2-alpine; echo '127.0.0.1 essai.example' >> /etc/hosts; sleep 5")
    sh("docker cp proxy:/data/caddy/pki/authorities/local/root.crt /usr/local/share/ca-certificates/essai.crt && update-ca-certificates")
    P.dc("up -d --wait postgres redis minio"); P.role()
    for i, k in (("api", "api"), ("worker", "api"), ("frontend", "frontend")): sh(f"docker pull -q {REG}-{k}:{V[0]} && docker tag {REG}-{k}:{V[0]} serveur-a-{i}:latest")
    P.dc("run --rm --no-deps -T api alembic upgrade head"); etab = P.graine(); deployer(V[0]); c1, c2 = etab[0]["comptes"], etab[1]["comptes"]
    threading.Thread(target=sonder, daemon=True).start()
    rev = lambda: P.sql("SELECT version_num FROM alembic_version")
    ecrits, docs = [], []
    def ecrire(nom):
        h = P.login(c1["comptable"]); f = P.s.get(f"{W}/api/v1/payments/invoices/", headers=h, params={"status": "PENDING", "page_size": 50}, timeout=30).json()["items"]
        f = next(x for x in f if x["id"] not in [e[0] for e in ecrits])
        r = P.s.post(f"{W}/api/v1/payments/register/", headers=h, json={"invoice_id": f["id"], "amount": 50000 + len(ecrits), "method": "CASH"}, timeout=30); ecrits.append((f["id"], 50000 + len(ecrits)))
        hs = P.login(c1["secretariat"]); data = b"%PDF-1.4\n" + secrets.token_bytes(4_000_000 if nom == V[2][:8] else 400_000)
        d = P.s.post(f"{W}/api/v1/storage/upload/", headers=hs, files={"file": ("essai.pdf", data)}, timeout=60)
        if d.status_code == 200: docs.append((d.json()["key"], hashlib.sha256(data).hexdigest()))
        ok(f"Écritures sous {nom} : encaissement et fichier", r.status_code == 201 and d.status_code == 200, f"{r.status_code}, {d.status_code}")
    def verifier(nom):
        paye = {l.split("|")[0]: float(l.split("|")[1]) for l in P.sql("SELECT invoice_id, sum(amount) FROM payments WHERE status='COMPLETED' GROUP BY 1").splitlines()}
        ok(f"{nom} : tous les encaissements présents", all(paye.get(i) == float(m) for i, m in ecrits), len(ecrits))
        h, h2 = P.login(c1["secretariat"]), P.login(c2["secretariat"]); bons = 0
        for k, emp in docs:
            r = P.s.get(f"{W}/api/v1/storage/presigned-url/{k}", headers=h, timeout=30); bons += r.status_code == 200 and hashlib.sha256(P.s.get(W + r.json()["url"], timeout=60).content).hexdigest() == emp
        ok(f"{nom} : fichiers relus à l'identique", bons == len(docs), f"{bons}/{len(docs)}")
        ok(f"{nom} : fichier d'une autre école refusé", P.s.get(f"{W}/api/v1/storage/presigned-url/{docs[0][0]}", headers=h2, timeout=30).status_code == 403)
        for r, p in (("direction", "/api/v1/analytics/dashboard-kpis/"), ("enseignant", "/api/v1/grades/?page_size=20"), ("parent", "/api/v1/parents/children/")):
            s = P.s.get(W + p, headers=P.login(c1[r]), timeout=30).status_code; ok(f"{nom} : écran {r}", s == 200, s)
        ecart = P.sql("SELECT count(*) FROM invoices i LEFT JOIN (SELECT invoice_id, sum(amount) s FROM payments WHERE status='COMPLETED' GROUP BY 1) p ON p.invoice_id=i.id WHERE abs(coalesce(paid_amount,0)-coalesce(s,0))>0.01")
        ok(f"{nom} : soldes égaux aux encaissements", ecart == "0", ecart)
    note(f"\n## Mises à jour\n- Départ {V[0][:8]}, base {rev()}"); ecrire(V[0][:8]); r0 = rev()
    deployer(V[1]); note(f"- Base {r0} → {rev()}"); ecrire(V[1][:8]); deployer(V[2]); ecrire(V[2][:8]); verifier(V[2][:8]); rf = rev()
    note("\n## Retours arrière, base inchangée")
    def restaurer(sha):
        P.jetons.clear(); t0 = time.time(); p = sh([str(D / "deploy/vps/scripts/images-rollback.sh"), "restaurer", sha[:8]], check=False)
        if not ok(f"images-rollback.sh restaurer {sha[:8]}", p.returncode == 0 and P.sante().get("release_sha") == sha[:8], f"{time.time() - t0:.0f} s, {coupure(t0)}, schéma {P.sante().get('components', {}).get('schema')}"): note("```\n" + (p.stdout + p.stderr).decode()[-1500:] + "\n```")
    restaurer(V[1]); verifier(f"Retour à {V[1][:8]}"); ecrire(f"{V[1][:8]} après retour")
    restaurer(V[0]); verifier(f"Retour à {V[0][:8]}, base en avance"); ecrire(f"{V[0][:8]} après retour")
    restaurer(V[2]); verifier(f"Retour en avant vers {V[2][:8]}"); ok("Aucune migration défaite", rev() == rf, rf)
    p = sh([str(D / "deploy/vps/scripts/images-rollback.sh"), "restaurer", "0000000"], check=False); ok("Version inconnue refusée, service intact", p.returncode != 0 and P.sante().get("release_sha") == V[2][:8])
    logs = P.dc("logs --no-color api worker").stdout.decode(); e = [l[-170:] for l in logs.splitlines() if " ERROR" in l or "Traceback" in l]; ok("Journaux de la version finale sans erreur", not e, "; ".join(e[:3]))
try: main()
except Exception as ex: bilan["echecs"] += 1; note(f"\n❌ INTERROMPU : {ex}"); traceback.print_exc()
stop.set(); fin()
