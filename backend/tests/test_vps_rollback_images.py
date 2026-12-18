"""deploy/vps/scripts/images-rollback.sh : un déploiement laisse toujours de quoi revenir en arrière.

Constat 2026-12-12 : plus aucune image de retour arrière sur le VPS, `compose build` réattribuant
:latest sans conserver l'image en service. Docker est simulé ; aucun service réel n'est touché.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
VPS = REPO_ROOT / "deploy" / "vps"
SCRIPT = VPS / "scripts" / "images-rollback.sh"

pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="dépôt complet requis (deploy/vps)")

CURRENT = "aaaaaaa1"

# Faux docker : l'état (conteneurs, étiquettes de la plus récente à la plus ancienne) est dans un JSON.
FAKE_DOCKER = '''#!/usr/bin/env python3
import fnmatch, json, os, sys
path = os.environ["FAKE_STATE"]
state = json.load(open(path)); a = sys.argv[1:]
state["calls"].append(" ".join(a))
def done(out="", code=0):
    json.dump(state, open(path, "w")); print(out, end=""); sys.exit(code)
if a[0] == "compose":
    if "ps" in a:
        done("cid-" + a[-1] + "\\n" if a[-1] in state["services"] else "")
    if "up" in a:
        for s in state["services"]:
            state["services"][s] = state["tags"][f"gsp-{s}:latest"]
    done()
if a[0] == "inspect":
    fmt, s = a[2], a[3][4:]
    if "Env" in fmt: done(f"PATH=/bin\\nRELEASE_SHA={state['sha']}\\n")
    done({"{{.Image}}": state["services"][s], "{{.Config.Image}}": f"gsp-{s}"}[fmt] + "\\n")
if a[0] == "tag":
    src = state["tags"].get(a[1], a[1])
    state["tags"] = {a[2]: src, **{k: v for k, v in state["tags"].items() if k != a[2]}}
    done()
if a[:2] == ["image", "ls"]:
    pattern = a[3].split("=", 1)[1]
    done("".join(k.split(":")[1] + "\\n" for k in state["tags"] if fnmatch.fnmatch(k, pattern)))
if a[:2] == ["image", "inspect"]: done(code=0 if a[2] in state["tags"] else 1)
if a[:2] == ["image", "rm"]: del state["tags"][a[2]]; done()
sys.exit("appel docker inattendu : " + " ".join(a))
'''


class Host:
    def __init__(self, tmp_path):
        self.repo = tmp_path / "repo"
        scripts = self.repo / "deploy" / "vps" / "scripts"
        scripts.mkdir(parents=True)
        self.script = scripts / SCRIPT.name
        self.script.write_text(SCRIPT.read_text())
        (self.repo / ".env.docker").write_text("VPS_DOMAIN=ecole.example\n")
        self.state_file = tmp_path / "state.json"
        self.health = {"status": "healthy", "release_sha": CURRENT}
        self.state = {
            "sha": CURRENT, "calls": [],
            "services": {s: f"sha256:{s}-current" for s in ("api", "worker", "frontend")},
            "tags": {f"gsp-{s}:latest": f"sha256:{s}-current" for s in ("api", "worker", "frontend")},
        }
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, body in {"docker": FAKE_DOCKER, "sudo": '#!/bin/sh\nexec "$@"\n',
                           "curl": '#!/bin/sh\nprintf %s "$FAKE_HEALTH"\n'}.items():
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)

    def add_version(self, sha):
        for s in ("api", "worker", "frontend"):
            self.state["tags"][f"gsp-{s}:rollback-{sha}"] = f"sha256:{s}-{sha}"

    def run(self, *args, **env):
        self.state_file.write_text(json.dumps(self.state))
        result = subprocess.run(
            ["bash", str(self.script), *args], capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "FAKE_STATE": str(self.state_file),
                 "FAKE_HEALTH": json.dumps(self.health), **env})
        self.state = json.loads(self.state_file.read_text())
        return result

    def versions(self, service="api"):
        return [t.split("rollback-")[1] for t in self.state["tags"] if t.startswith(f"gsp-{service}:rollback-")]


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_running_images_are_tagged_for_the_three_services(host):
    result = host.run("preserver")
    assert result.returncode == 0, result.stderr
    for s in ("api", "worker", "frontend"):
        assert host.state["tags"][f"gsp-{s}:rollback-{CURRENT}"] == f"sha256:{s}-current"


def test_only_the_last_versions_are_kept(host):
    for sha in ("bbbbbbb1", "bbbbbbb2", "bbbbbbb3", "bbbbbbb4"):  # de la plus récente à la plus ancienne
        host.add_version(sha)
    assert host.run("preserver").returncode == 0
    for s in ("api", "worker", "frontend"):
        assert host.versions(s) == [CURRENT, "bbbbbbb1", "bbbbbbb2"]


def test_first_installation_has_nothing_to_keep(host):
    host.state["services"] = {}
    assert host.run("preserver").returncode == 0
    assert host.versions() == []


@pytest.mark.parametrize("sha", ["", "unknown", "abc;rm"])
def test_unknown_running_version_stops_the_deployment(host, sha):
    host.state["sha"] = sha
    assert host.run("preserver").returncode != 0
    assert host.versions() == []


def test_incomplete_set_is_refused_before_any_tag(host):
    del host.state["services"]["worker"]
    assert host.run("preserver").returncode != 0
    assert host.versions() == []


def test_restore_puts_the_version_back_and_keeps_the_one_left(host):
    host.add_version("bbbbbbb1")
    host.health["release_sha"] = "bbbbbbb1"
    result = host.run("restaurer", "bbbbbbb1")
    assert result.returncode == 0, result.stderr
    assert host.state["services"] == {s: f"sha256:{s}-bbbbbbb1" for s in ("api", "worker", "frontend")}
    assert set(host.versions()) == {CURRENT, "bbbbbbb1"}


def test_restore_never_drops_its_own_target(host):
    for sha in ("bbbbbbb1", "bbbbbbb2", "bbbbbbb3"):
        host.add_version(sha)
    host.health["release_sha"] = "bbbbbbb3"
    assert host.run("restaurer", "bbbbbbb3").returncode == 0
    assert host.state["services"]["api"] == "sha256:api-bbbbbbb3"


def test_restore_changes_nothing_when_an_image_is_missing(host):
    host.add_version("bbbbbbb1")
    del host.state["tags"]["gsp-frontend:rollback-bbbbbbb1"]
    before = dict(host.state["tags"])
    assert host.run("restaurer", "bbbbbbb1").returncode != 0
    assert host.state["tags"] == before
    assert not any(" up " in c for c in host.state["calls"])


def test_restore_fails_when_another_version_answers(host):
    host.add_version("bbbbbbb1")
    assert host.run("restaurer", "bbbbbbb1").returncode != 0


def _deploy_lines():
    # Lignes de commande de deploy.sh, sans commentaires ; l'indentation (boucles) est ignorée.
    lines = [l.strip() for l in (VPS / "deploy.sh").read_text().splitlines()]
    return [l for l in lines if l and not l.startswith("#")]


def test_deploy_keeps_the_images_before_building():
    lines = _deploy_lines()
    keep = next(i for i, l in enumerate(lines) if "images-rollback.sh preserver" in l)
    builds = [i for i, l in enumerate(lines) if l.startswith("$C build")]
    assert builds and all(keep < b for b in builds)


def test_deploy_waits_for_a_calm_host_before_changing_anything():
    # Hôte partagé (2026-12-18 : charge 36 pendant la construction) : rien ne doit
    # commencer, pas même le pull, avant que la charge soit retombée.
    lines = _deploy_lines()
    calm = next(i for i, l in enumerate(lines) if "attendre-calme.sh" in l)
    first_change = next(i for i, l in enumerate(lines) if l.startswith(("git pull", "./deploy/vps/scripts/images-rollback.sh", "$C ")))
    assert calm < first_change


def test_deploy_builds_one_image_at_a_time():
    lines = _deploy_lines()
    builds = [l for l in lines if l.startswith("$C build")]
    # Une seule commande de build, dans une boucle par service : jamais « build » sans service.
    assert builds == ['$C build --build-arg RELEASE_SHA="$SHA" "$service"']
    assert "for service in api worker frontend; do" in lines


def test_calm_guard_gives_up_without_side_effects(tmp_path):
    load = tmp_path / "loadavg"
    load.write_text("36.41 13.39 6.69 1/100 1\n")
    env = {**os.environ, "FICHIER_CHARGE": str(load), "ATTENTE_MAX_S": "1", "PAS_S": "1"}
    busy = subprocess.run([str(VPS / "scripts" / "attendre-calme.sh")], env=env, capture_output=True, text=True)
    assert busy.returncode == 3 and "abandon" in busy.stderr
    load.write_text("2.10 2.00 2.00 1/100 1\n")
    calm = subprocess.run([str(VPS / "scripts" / "attendre-calme.sh")], env=env, capture_output=True, text=True)
    assert calm.returncode == 0
