"""Socle des essais #677 : pile de production jetable, données fictives."""
import json, os, re, secrets, shutil, subprocess, time
from pathlib import Path
import requests

BASE = Path("/srv/gsp"); BASE.mkdir(parents=True, exist_ok=True)
REG = "ghcr.io/skaba89/gestion-scolaire-pro"
lignes, bilan = [], {"echecs": 0}

def note(t): print(t, flush=True); lignes.append(t)
def ok(nom, cond, detail=""):
    bilan["echecs"] += not cond
    note(f"- {'✅' if cond else '❌'} {nom}{' — ' + str(detail) if detail != '' else ''}"); return cond
def sh(cmd, check=True, **k):
    p = subprocess.run(cmd, shell=isinstance(cmd, str), executable="/bin/bash" if isinstance(cmd, str) else None, capture_output=True, **k)
    if check and p.returncode:
        raise RuntimeError(f"code {p.returncode} : {str(cmd)[:200]}\n{p.stdout.decode(errors='replace')[-1200:]}\n{p.stderr.decode(errors='replace')[-1500:]}")
    return p
class Pile:
    def __init__(self, d, web, plus=""): self.d, self.web, self.plus = d, web, plus
    def dc(self, args, **k):
        return sh(f"docker compose --project-directory {self.d} --env-file {self.d}/.env.docker -f {self.d}/docker-compose.yml -f {self.d}/deploy/vps/docker-compose.vps.yml{self.plus} {args}", **k)
    def sql(self, q): return self.dc("exec -T postgres psql -X -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow -At", input=q.encode()).stdout.decode().strip()
    def env(self, modele, **sup):
        pg, app, redis = (secrets.token_hex(16) for _ in range(3)); self.pg = pg; self.app = app
        e = re.sub(r"(?m)^(DATABASE_URL\w*)=.*$", rf"\1=postgresql+psycopg://schoolflow_app:{app}@postgres:5432/schoolflow", modele.read_text())
        e = e.replace("CHANGE_ME_strong_password_here", pg).replace("CHANGE_ME_redis_password_here", redis)
        e = re.sub(r"CHANGE_ME\w*", lambda m: secrets.token_hex(32), e).replace("DSIG_AI_SYNTHETIC_DATA=\n", "")
        for k, v in sup.items(): e = re.sub(rf"(?m)^{k}=.*\n", "", e) + f"\n{k}={v}\n"
        e += f"DATABASE_URL_MIGRATIONS=postgresql+psycopg://schoolflow:{pg}@postgres:5432/schoolflow\n"
        (self.d / ".env.docker").write_text(e)
    def role(self):
        self.dc(f"exec -T postgres psql -X -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow -v admin_role_name=schoolflow -v app_role_password={self.app}",
                input=(self.d / "infra/azure/sql/create_app_role.sql").read_bytes())
    def graine(self):
        c = BASE / "comptes"; c.mkdir(); os.chown(c, 1000, 1000); u = f"postgresql+psycopg://schoolflow:{self.pg}@postgres:5432/schoolflow"
        p = self.dc(f"run --rm --no-deps -T -v {c}:/comptes -e DEMO_SEED_ALLOW=1 -e DEMO_CREDENTIALS_FILE=/comptes/c.json -e DATABASE_URL={u} -e DATABASE_URL_SYNC={u} api python -m scripts.seed_demo_presentation")
        note("- " + p.stdout.decode().strip().splitlines()[-1].split(". Comptes")[0])
        return json.loads((c / "c.json").read_text())["etablissements"]
    def sante(self):
        try: return self.s.get(f"{self.web}/api/health/ready", timeout=10).json()
        except (requests.RequestException, ValueError): return {}
    s, jetons = requests.Session(), {}
    def login(self, c):
        if (vu := self.jetons.get(c["email"])) and time.time() - vu[0] < 1200: return vu[1]
        for _ in range(9):  # limite normale : 5 connexions par minute
            r = self.s.post(f"{self.web}/api/v1/auth/login/", data={"username": c["email"], "password": c["mot_de_passe"]}, timeout=30)
            if r.status_code != 429: break
            time.sleep(10)
        r.raise_for_status(); self.jetons[c["email"]] = (time.time(), {"Authorization": "Bearer " + r.json()["access_token"]})
        return self.jetons[c["email"]][1]
def fin():
    note(f"\n**{'RÉUSSI' if not bilan['echecs'] else str(bilan['echecs']) + ' ÉCHEC(S)'}**"); Path("/srv/bilan.md").write_text("\n".join(lignes))
    raise SystemExit(bool(bilan["echecs"]))
