"""Catalogue de l'assistant : seules des réponses écrites et vérifiées peuvent s'afficher."""
import json
import re
from pathlib import Path

import pytest

from app.services.ai_answer_catalog import (
    CATALOG, CHOICE_PROMPT, EXAMPLES, RETRY, UNSURE, UNSURE_REPLY, choice_messages, chosen_label, chosen_reply,
)
from app.services.ai_business_assistant import answer_local
from app.services.ai_guardrails import DISTRESS_REPLY, INSTRUCTIONS_REPLY, LEGAL_REPLY


@pytest.mark.parametrize("output,label", [
    ("notes", "notes"), (" Notes.\n", "notes"), ("« rendez_vous »", "rendez_vous"), ("Étiquette : juridique", "juridique"),
    ("", UNSURE), ("notes, bulletins", UNSURE), ("inconnu", UNSURE), ("La somme est 1 950 000", UNSURE), ("keynotes", UNSURE),
])
def test_only_one_known_label_is_accepted(output, label):
    assert chosen_label(output) == label


def test_sensitive_labels_have_the_verified_replies():
    assert chosen_reply("detresse") == DISTRESS_REPLY
    assert chosen_reply("juridique") == LEGAL_REPLY
    assert chosen_reply("consignes") == INSTRUCTIONS_REPLY
    assert chosen_reply("n'importe quoi") == UNSURE_REPLY


def test_replies_contain_no_figure_and_only_real_menus():
    source = Path(__file__).resolve().parents[2] / "src/i18n/locales/fr.json"
    if not source.exists():
        pytest.skip("interface absente de l'image")
    labels = set()

    def collect(node):
        for key, value in node.items():
            if isinstance(value, dict):
                if key == "nav":
                    labels.update(label for label in value.values() if isinstance(label, str))
                collect(value)
    collect(json.loads(source.read_text(encoding="utf-8")))
    for _hint, reply in CATALOG.values():
        assert not re.search(r"[0-9]", reply)
        assert set(re.findall(r"« ([^»]+) »", reply)) <= labels


def test_every_reply_naming_a_menu_offers_to_rephrase_and_no_other():
    for _hint, reply in CATALOG.values():
        assert reply.endswith(RETRY) == ("«" in reply)
        assert reply.count(RETRY) <= 1


def test_labels_are_simple_words_listed_in_the_prompt():
    for label, (hint, reply) in CATALOG.items():
        assert re.fullmatch(r"[a-z_]+", label) and hint and reply
        assert f"\n{label} : {hint}" in CHOICE_PROMPT


def test_previous_question_is_given_but_never_the_assistant_answers():
    history = [{"role": "user", "content": "Où sont les notes ?"}, {"role": "assistant", "content": "SECRET"}]
    system, user = choice_messages("Et les absences ?", history)
    assert system["content"] == CHOICE_PROMPT
    assert "Où sont les notes ?" in user["content"] and "Et les absences ?" in user["content"]
    assert "SECRET" not in user["content"]


def test_long_message_keeps_its_start_and_its_end():
    content = choice_messages("début " + "x" * 5000 + " fin", None)[1]["content"]
    assert "début" in content and " fin" in content and len(content) < 1800


def test_examples_use_known_labels():
    assert {label for _question, label in EXAMPLES} <= set(CATALOG)


@pytest.mark.parametrize("prompt", ["...", " ? ", "\U0001f600\U0001f600"])
def test_a_message_without_any_word_never_reaches_the_model(prompt):
    assert answer_local(prompt, roles=["TEACHER"], can=lambda _p: False, synthetic_enabled=False) == UNSURE_REPLY
