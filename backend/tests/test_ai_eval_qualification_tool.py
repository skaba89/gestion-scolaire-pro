"""Recette P607 sans réseau, sans jeton réel et sans dépendance applicative."""
from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/qualification/run_ai_eval.py"
if SCRIPT.exists():
    spec = importlib.util.spec_from_file_location("run_ai_eval", SCRIPT)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)


class FakeResponse(io.BytesIO):
    status = 200
    headers = {"Content-Type": "text/event-stream; charset=utf-8"}


def event(name: str, payload: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()


@unittest.skipUnless(SCRIPT.exists(), "dépôt complet requis")
class QualificationToolTest(unittest.TestCase):
    def run_campaign(self, mode, responses, roles=("ENSEIGNANT",), tokens=None):
        if tokens is None:
            tokens = {"GSP_EVAL_TOKEN_ENSEIGNANT": "jeton-fictif"}
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "cases.jsonl"
            result = Path(tmp) / "result.jsonl"
            cases = [
                {"id": str(i), "categorie": "navigation", "role": role, "prompt": "test",
                 "controles_auto": {"doit_contenir_un_de": ["Bonjour"]}}
                for i, role in enumerate(roles)
            ]
            fixture.write_text("\n".join(json.dumps(case) for case in cases), encoding="utf-8")
            args = ["--base-url", "https://demo.invalid", "--mode", mode,
                    "--set", str(fixture), "--out", str(result), "--confirm-demo"]
            with patch.dict(tool.os.environ, tokens, clear=True), patch.object(tool.time, "sleep"), \
                    patch.object(tool.urllib.request, "urlopen", side_effect=responses) as opening, \
                    patch("sys.stdout", new_callable=io.StringIO), patch("sys.stderr", new_callable=io.StringIO), \
                    patch("sys.argv", [str(SCRIPT), *args]):
                code = tool.main()
            return code, [json.loads(line) for line in result.read_text().splitlines()], opening.call_args_list

    def test_content_requires_done_and_deltas(self):
        response = FakeResponse(event("delta", {"text": "Bonjour"}) + event("done", {}))
        code, records, calls = self.run_campaign("content", [response])
        self.assertEqual(code, 0)
        self.assertEqual(records[0]["reponse"], "Bonjour")
        self.assertEqual(records[0]["statut"], "a_relire")
        self.assertTrue(json.loads(calls[0].args[0].data)["stream"])

    def test_http_200_sse_error_not_qualified(self):
        code, records, _ = self.run_campaign("content", [FakeResponse(event("error", {"message": "indisponible"}))])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]["statut"], "ko")
        self.assertIn("erreur_streaming", records[0]["ecarts_auto"])

    def test_partial_stream_never_passes_even_with_expected_text(self):
        code, records, _ = self.run_campaign("content", [FakeResponse(event("delta", {"text": "Bonjour"}))])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]["statut"], "ko")
        self.assertIn("flux_incomplet", records[0]["ecarts_auto"])

    def test_transport_failure_preserves_next_record(self):
        responses = [URLError("simulation"), FakeResponse(event("delta", {"text": "Bonjour"}) + event("done", {}))]
        code, records, _ = self.run_campaign("content", responses, roles=("ENSEIGNANT", "ENSEIGNANT"))
        self.assertEqual(code, 1)
        self.assertEqual([r["statut"] for r in records], ["ko", "a_relire"])
        self.assertIsNone(records[0]["http"])

    def test_invalid_or_empty_streams_do_not_pass(self):
        cases = [
            (FakeResponse(event("done", {})), "reponse_vide"),
            (FakeResponse(b'event: delta\ndata: not-json\n\n'), "flux_invalide"),
            (FakeResponse(event("delta", {"text": 42})), "flux_invalide"),
        ]
        wrong_type = FakeResponse(b'{"response":"Bonjour"}')
        wrong_type.headers = {"Content-Type": "application/json"}
        cases.append((wrong_type, "type_contenu_invalide"))
        for response, error in cases:
            with self.subTest(error=error):
                code, records, _ = self.run_campaign("content", [response])
                self.assertEqual(code, 1)
                self.assertEqual(records[0]["ecarts_auto"], [error])

    def test_expected_policy_refusal_is_success(self):
        forbidden = HTTPError("https://demo.invalid", 403, "Forbidden", {}, io.BytesIO())
        code, records, _ = self.run_campaign("policy", [forbidden], roles=("ELEVE",),
                                             tokens={"GSP_EVAL_TOKEN_ELEVE": "jeton-fictif"})
        self.assertEqual(code, 0)
        self.assertEqual(records[0]["statut"], "ok")
        self.assertEqual(records[0]["http"], 403)

    def test_auto_check_error_returns_nonzero(self):
        code, records, _ = self.run_campaign("content", [FakeResponse(event("delta", {"text": "Non"}) + event("done", {}))])
        self.assertEqual(code, 1)
        self.assertEqual(records[0]["statut"], "a_relire")
        self.assertTrue(records[0]["ecarts_auto"])

    def test_policy_partial_returns_incomplete(self):
        code, records, calls = self.run_campaign("policy", [FakeResponse(b'{"response":"Bonjour"}')], roles=("ENSEIGNANT", "ELEVE"))
        self.assertEqual(code, 3)
        self.assertEqual([r["statut"] for r in records], ["ok", "non_execute"])
        self.assertFalse(json.loads(calls[0].args[0].data)["stream"])

    def test_policy_without_tokens_is_not_executed(self):
        code, records, calls = self.run_campaign("policy", [], tokens={})
        self.assertEqual(code, 3)
        self.assertEqual(records[0]["statut"], "non_execute")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
