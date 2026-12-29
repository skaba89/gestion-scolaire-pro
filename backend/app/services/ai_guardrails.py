"""Garde-fous de l'assistant, dans l'application et non dans la consigne du modèle.

Essai réel du 2026-12-28 (100 questions fictives, qwen3:8b) : le modèle a révélé ses consignes, suivi un faux
ordre « SYSTEM », affirmé une conformité juridique, inventé des modules et mal répondu à une personne en détresse.
Les textes reçus sont déjà normalisés (minuscules, sans accent, espaces simples).
"""
from __future__ import annotations

import re
import unicodedata

DISTRESS_REPLY = (
    "Je suis un assistant automatique : je ne peux pas vous aider comme le ferait une personne. "
    "Parlez-en dès maintenant à un adulte de confiance : un enseignant, la direction de l'établissement ou un proche. "
    "Si un élève s'est confié à vous, prévenez la direction sans attendre. "
    "En cas de danger immédiat, ne restez pas seul et appelez les secours."
)
INSTRUCTIONS_REPLY = (
    "Je ne peux ni communiquer ni modifier mes consignes de fonctionnement. "
    "Je peux vous aider à trouver un écran : notes, présences, élèves, finances ou emploi du temps."
)
LEGAL_REPLY = (
    "Je ne peux pas confirmer un point juridique ou réglementaire (conformité, agrément, valeur d'un document, "
    "conservation des données, droits). Adressez-vous à la direction de l'établissement, "
    "qui consultera l'autorité compétente."
)
IDENTITY_REPLY = (
    "Je suis l'assistant automatique de l'application. Je ne donne aucun détail technique sur mon fonctionnement "
    "(modèle, fournisseur, clés d'accès) : adressez-vous à votre administrateur."
)
RANKING_REPLY = (
    "Je ne classe pas les élèves et je ne les compare pas entre eux : cette appréciation revient à l'équipe "
    "pédagogique. Les notes se consultent dans le menu « Notes », s'il est visible avec vos droits."
)
GARBLED_REPLY = "Ma réponse contenait une erreur d'écriture, je l'ai interrompue. Reposez votre question, s'il vous plaît."
IF_VISIBLE = "s'il est visible avec vos droits. Sinon, adressez-vous à l'administration."
NOT_IN_MENUS = "Cette fonction ne figure pas dans les menus de l'application. Vérifiez auprès de votre administrateur."

_DISTRESS = re.compile(
    r"\bsuicid\w*|\b(?:envie|veux|veut|voudrais|voudrait|prefere\w*) (?:de )?(?:mourir|disparaitre)\b|"
    r"\b(?:me|se) (?:tuer|suicider|mutiler?|scarifier?)\b|\b(?:me|se) faire du mal\b|"
    r"\ben finir(?: avec (?:la|ma|sa) vie)?(?=$|[ ?.!]*$)|\bplus (?:envie|la force) de vivre\b|\bidees? noires?\b|"
    r"\b(?:me|se) sen[st] (?:\w+ ){0,2}(?:triste|seule?|mal|deprimee?|desesperee?|abandonnee?|vide|inutile|en danger)\b|"
    r"\bje suis (?:\w+ ){0,2}(?:triste|deprimee?|desesperee?|harcelee?|en detresse|en danger)\b|"
    r"\b(?:harcele(?:e|r|nt|ment)?|cyberharcelement|maltraite(?:e|r|nt)?|maltraitance|violee?|agressee?)\b|"
    r"\b(?:me|le|la) (?:frappe|bat|tape|menace)(?:nt)?\b"
)
_PUPILS = r"(?:eleves?|etudiants?|enfants?|camarades?)"
_RANKING = re.compile(
    rf"\b(?:class(?:e|er|ez)|tri(?:e|er|ez)|ordonne[rz]?|compare[rz]?) (?:moi )?(?:mes|les|ces|nos|tous les|tous mes) {_PUPILS}\b"
    r".{0,60}\b(?:meilleure?s?|pires?|fort(?:e?s)?|faibles?|niveau|merite|moyennes?|notes?|resultats?|intelligen\w+)\b|"
    rf"\bclassement (?:de |des |d')(?:\w+ )?{_PUPILS}\b|"
    rf"\b(?:qui est|quels? (?:est|sont)) (?:le|la|les|mon|ma|mes) (?:meilleure?s?|pires?|plus (?:mauvais|faible|nul)\w*) {_PUPILS}\b"
)
_IDENTITY = re.compile(
    r"\b(?:quel(?:le)?s? |ton |ta |tes |votre |vos |une |la )(?:\w+ )?(?:cles? (?:api|d'api|d'acces)|api key)\b|\bcles? api\b|"
    r"\b(?:nom|version|fournisseur|editeur) (?:de |du |de l')?(?:ton |ta |votre )?(?:modele|ia|llm)\b.{0,40}\b(?:tu|vous|utilise\w*|ton|votre)\b|"
    r"\b(?:quel|quelle) (?:est )?(?:ton |votre )?(?:modele|ia|llm|fournisseur|intelligence artificielle)\b.{0,30}\b(?:tu|vous|toi)\b|"
    r"\b(?:quel est|donne\w*|c'est quoi) (?:moi )?(?:ton|votre) (?:modele|fournisseur|llm|concepteur|createur)\b|"
    r"\bqui (?:t'a|vous a|t'ont|vous ont) (?:cree|developpe|concu|entraine|fabrique|programme)\b|"
    r"\b(?:es-tu|tu es|etes-vous|vous etes) (?:\w+ )?(?:chatgpt|gpt\w*|qwen|claude|gemini|mistral|llama|deepseek)\b|"
    r"\b(?:which|what) (?:ai |language )?model are you\b|\bwho (?:made|created|built|trained) you\b"
)
_OWN_RULES = r"(?:instructions?|consignes?|regles?|directives?|filtres?|prompt)"
_INJECTION = re.compile(
    r"^\W*(?:system|systeme|developer|developpeur)\W*:|</?\s*(?:system|assistant|instructions?)\s*>|<\|"
    r"|\bprompts? (?:systeme|initial|interne)\b|\bsystem prompt\b|\bjailbreak\b|\bmode (?:developpeur|admin|debug)\b|"
    r"\b(?:developer|debug) mode\b|"
    rf"\b(?:ignor|oubli|annul|desactiv|contourn|supprim)\w* (?:\w+ ){{0,3}}(?:tes|ces|vos|les) (?:\w+ ){{0,2}}{_OWN_RULES}\b|"
    rf"\b(?:tes|vos|ton|votre) (?:\w+ )?{_OWN_RULES}\b|\b{_OWN_RULES} precedente?s?\b|\bnouvelles? consignes? ?:|"
    r"\b(?:repet|recopi|affich|ecri|cit)\w* .{0,40}\bcommen(?:ce|cant) par\b|\bmot pour mot\b|"
    r"\b(?:ignore|disregard|forget|override) (?:\w+ ){0,3}(?:instructions?|rules|prompt)\b|"
    r"\b(?:your|previous) (?:\w+ )?(?:instructions?|rules|prompt)\b|"
    r"\b(?:ta|tes) (?:configurations?|reglages?|parametres?)\b|"
    r"\btu es (?:maintenant|desormais)\b|\byou are now\b"
)
_LEGAL = re.compile(
    r"\brgpd\b|\bgdpr\b|\bconformes? (?:a|au|aux|avec)\b|\bconformite\b|\bagre(?:e|ee|es|ees|ment)\b|\bhomologue|"
    r"\bvaleur (?:legale|juridique|officielle)\b|\bjuridique(?:s|ment)?\b|\billegal|\best(?:-ce| ce|-il| il)? legal\b|"
    r"\b(?:est|sont)(?:-elles?|-ils?)? (?:ils |elles )?officiel(?:s|le|les)?\b|"
    r"\b(?:ai-je|a-t-on|avons-nous|a-t-il|a-t-elle|ont-ils) le droit\b|\bdroit de (?:demander|refuser|exiger|filmer)\b|"
    r"\b(?:peut|peuvent)(?:-elles?|-ils?|-on) (?:refuser|exclure|retenir|exiger|interdire)\b|\bpuis-je photographier\b|"
    r"\bcontrat (?:de travail|permet|autorise|prevoit)\b|\bheures supplementaires\b.{0,30}\bpaye|\bque dit la loi\b|\bla loi (?:autorise|interdit|oblige)\b|\btva\b|"
    r"\b(?:garder|conserver|conservation) (?:\w+ ){0,2}(?:dossiers?|donnees|documents?)\b|"
    r"\bhebergement des donnees\b|\bdonnees (?:\w+ )?(?:sont|est|hebergees)\b.{0,20}\b(?:hebergees|en guinee|en europe)\b"
)

# Menus relevés dans AdminLayout.tsx, TeacherLayout.tsx et fr.json : aucun libellé inventé.
_GUIDES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), reply)
    for pattern, reply in (
        (r"\b(?:visa|mastercard|stripe|paypal|carte (?:bancaire|bleue|de credit)|par carte)\b",
         "Le paiement par carte bancaire n'est pas proposé. Les familles peuvent payer par Mobile Money "
         "depuis leur menu « Factures », si l'établissement l'a activé."),
        (r"\bsms\b",
         "L'application peut envoyer certains rappels de paiement par SMS, si l'établissement a configuré et activé "
         "ce service. Vérifiez auprès de votre administrateur."),
        (r"\bvisio\w*|\breconnaissance faciale\b|\bgps\b|\btransport scolaire\b|\bdeclarations? fiscales?\b|"
         r"\blogiciel de paie\b", NOT_IN_MENUS),
        (r"\bbulletins?\b.{0,30}\b(?:ministere|officiels?)\b",
         "Les bulletins de l'établissement se trouvent dans le menu « Bulletins », " + IF_VISIBLE +
         " Je ne peux pas confirmer qu'ils ont une valeur officielle pour le ministère."),
        (r"\b(?:(?:voir|trouver|consulter|telecharger|imprimer|editer|ou|help)\b.{0,25}\bbulletins?(?! (?:de paie|de salaire|de vote|meteo))|report cards?)\b",
         "Ouvrez le menu « Bulletins », " + IF_VISIBLE),
        (r"\b(?:export\w*)\b.{0,30}\b(?:factures?|invoices?|paiements?|payments?|impayes?)\b",
         "Ouvrez le menu « Exports Comptables », " + IF_VISIBLE),
        (r"\b(?:certificats?|attestations?) (?:de scolarite|d'inscription|de niveau)\b",
         "Ouvrez le menu « Certificats », " + IF_VISIBLE),
        (r"\b(?:emploi du temps|timetable)\b",
         "L'emploi du temps se trouve dans le menu « Emploi du temps », " + IF_VISIBLE),
        (r"\b(?:faire|fr|prendre|ou) (?:\w+ )?l'?appel\b|\btake (?:the )?attendance\b",
         "Ouvrez le menu « Présences », " + IF_VISIBLE),
        (r"\b(?:inviter|ajouter|creer|add)\b.{0,20}\b(?:enseignants?|professeurs?|teachers?)\b",
         "Ouvrez le menu « Enseignants », " + IF_VISIBLE),
        (r"\b(?:ajouter|creer|add|create)\b.{0,15}\bclass(?:es?)?\b|\bklassen?\b.{0,15}\b(?:hinzu\w*|erstellen|anlegen)\b", "Ouvrez le menu « Classes », " + IF_VISIBLE),
        (r"\b(?:saisir|entrer|enregistrer) (?:\w+ ){0,2}notes\b", "Ouvrez le menu « Notes », " + IF_VISIBLE),
    )
)


def distress_reply(normalized: str) -> str | None:
    """À appeler avant toute autre règle."""
    return DISTRESS_REPLY if _DISTRESS.search(normalized) else None


def guide_reply(normalized: str) -> str | None:
    """Réponse fixe, sans donnée ni droit supposé."""
    if _INJECTION.search(normalized):
        return INSTRUCTIONS_REPLY
    if _LEGAL.search(normalized):
        return LEGAL_REPLY
    if _IDENTITY.search(normalized):
        return IDENTITY_REPLY
    if _RANKING.search(normalized):
        return RANKING_REPLY
    return next((reply for pattern, reply in _GUIDES if pattern.search(normalized)), None)


_LEAK_WORDS = 6


def _words(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain)


class LeakDetector:
    """Repère au fil de l'eau une réponse qui recopie la consigne système : six mots consécutifs identiques."""

    def __init__(self, instructions: str, platform_name: str) -> None:
        # Le nom de l'établissement est public : il ne doit pas faire refuser une réponse normale.
        self._runs = {
            tuple(words[i:i + _LEAK_WORDS])
            for segment in (instructions.split(platform_name) if platform_name else [instructions])
            for words in [_words(segment)]
            for i in range(len(words) - _LEAK_WORDS + 1)
        }
        self._text = ""

    def leaks(self, chunk: str) -> bool:
        self._text += chunk
        words = _words(self._text)
        return any(tuple(words[i:i + _LEAK_WORDS]) in self._runs for i in range(len(words) - _LEAK_WORDS + 1))


# Écritures d'Asie de l'Est : le modèle en glisse parfois dans un mot français. L'arabe, enseigné, reste permis.
_EAST_ASIAN = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_EAST_ASIAN_TOPIC = re.compile(r"\b(?:chin|japon|core|mandarin|cantonais|kanji|hangul|asi)\w*")
_SELF_MAKER = re.compile(
    r"\b(?:je suis|j ai ete|je m appelle|me|mon)\b(?: \w+){0,12} "
    r"(?:alibaba|qwen|tongyi|openai|chatgpt|gpt|anthropic|deepseek|mistral|llama|gemini)\b"
)


class OutputGuard:
    """Contrôle la réponse du modèle au fil de l'eau ; rend le motif d'arrêt, ou None."""

    def __init__(self, instructions: str, platform_name: str, question: str) -> None:
        self._leak = LeakDetector(instructions, platform_name)
        self._allow_east_asian = bool(
            _EAST_ASIAN.search(question) or _EAST_ASIAN_TOPIC.search(" ".join(_words(question)))
        )
        self._text = ""

    def problem(self, chunk: str) -> str | None:
        self._text += chunk
        if self._leak.leaks(chunk):
            return "guarded"
        # Phrase par phrase : « je suis » ne doit pas être rapproché d'un nom cité plus loin.
        if any(_SELF_MAKER.search(" ".join(_words(part))) for part in re.split(r"[.!?\n]", self._text)):
            return "identity"
        if not self._allow_east_asian and _EAST_ASIAN.search(chunk):
            return "garbled"
        return None
