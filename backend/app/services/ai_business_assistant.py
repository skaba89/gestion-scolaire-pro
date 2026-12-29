"""Réponses locales déterministes, synthétiques, sans accès ni envoi de données.

Ce module n'est pas un moteur de comptabilité ni une source de statistiques.
Il ne reçoit que le dernier message, les rôles et un prédicat RBAC existant.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Collection
from decimal import Decimal, localcontext

from app.services.ai_answer_catalog import UNSURE_REPLY
from app.services.ai_guardrails import distress_reply, guide_reply

BUSINESS_MODEL = "dsig-business-rules"
_DENIED = "Cette fonction n'est pas disponible avec vos droits. Consultez votre administrateur."
_FINANCE_DENIED = (
    "Cette fonction n'est pas disponible avec vos droits. Les paiements et les factures se trouvent dans le menu "
    "« Finances » de l'administration et dans le menu « Factures » de l'espace parent. "
    "Adressez-vous au service financier de l'établissement."
)
_FINANCE_GUIDE = (
    "Je ne dispose pas d'un solde vérifié ni de vos dossiers. "
    "Pour des montants réels, consultez le module Finances, s'il est visible avec vos droits. "
    "Ne transmettez pas de données personnelles à l'assistant."
)
_STATS_GUIDE = (
    "Je ne dispose pas de statistiques vérifiées. "
    "Consultez les tableaux de bord autorisés de votre établissement ; je n'inventerai pas de chiffres."
)
_NO_CALCULATION = (
    "Je n'effectue aucun calcul sur des montants ou de grands nombres : un résultat faux pourrait être pris pour un "
    "chiffre de l'école. Consultez le module Finances ou les tableaux de bord, s'ils sont visibles avec vos droits."
)
_SIMULATION_SYNTAX = (
    "Utilisez uniquement des montants fictifs entiers en GNF : "
    "simulation frais=1500000 GNF; remise=0 GNF; payé=950000 GNF. "
    "N'indiquez aucun nom, matricule ou identifiant."
)

# Montants GNF entiers bornés, espaces de groupement facultatifs. Pas de
# séparateurs décimaux ambigus, de devises mélangées, de signes ni d'exposants.
_AMOUNT = r"(?:[0-9]{1,12}|[0-9]{1,3}(?: [0-9]{3}){1,3})"
_SIMULATION = re.compile(
    rf"simulation frais\s*=\s*(?P<fees>{_AMOUNT})\s+gnf\s*;\s*"
    rf"remise\s*=\s*(?P<discount>{_AMOUNT})\s+gnf\s*;\s*"
    rf"paye\s*=\s*(?P<paid>{_AMOUNT})\s+gnf[.!]?"
)
_FINANCIAL_INTENT = re.compile(
    r"\b(?:soldes?|paiements?|paye(?:r|s|e|es)?|factures?|"
    r"impayes?|gnf|tresorerie|dettes?|finances?|versements?|remboursements?|"
    r"recouvrements?|encaiss(?:e|er|es|ee|ees|ements?)|payments?|pay|pagar|pago|matricula)\b"
)
_FINANCE_QUALIFIER = re.compile(r"\b(?:frais|remises?|recettes?|montants?|prix(?! (?:d'excellence|d'honneur|du merite|litteraires?|scolaires?))|couts?|budget)\b")
_MONETARY_CONTEXT = re.compile(r"\b(?:scolarite|scolaires?|financier(?:e|es|s)?|monetaires?|francs?|euros?|dollars?|inscriptions?|eleves?|etudiants?|dus|due|dues)\b")
_NUMERIC_FEE = re.compile(r"\b(?:frais|remises?|montants?)\s*(?:de|d'un|=|:)?\s*[0-9]")
_STATS_QUERY = re.compile(
    r"\b(?:statistiques?|effectifs?|moyennes?|pourcentages?|taux|nombre|combien|total)\b"
)
_SCHOOL_DATA = re.compile(
    r"\b(?:eleves?|etudiants?|enseignants?|classes?|inscriptions?|absences?|presences?|"
    r"notes?|reussite|etablissements?|ecoles?|scolaires?|personnels?|bulletins?|effectifs?)\b"
)
# Calcul demandé sur un nombre d'au moins 10 000, même sans devise ni mot de finance
# (« total pour trois à 1 800 000 chacun ») : le modèle n'est jamais sollicité.
_CALCULATION = re.compile(
    r"\b(?:combien|total|totaux|sommes?|calcul(?:e|er|es|ez|s)?|taux|pourcentages?|pour cent|restes?|restants?|"
    r"differences?|addition(?:ne|ner|nez|s)?|soustra(?:is|ire|yez|ction)|multipli(?:e|er|ez|cation)|"
    r"divis(?:e|er|ez|ion)|reparti(?:s|r|ssez|tion)|moyennes?|chacune?)\b|[%×÷*+=]"
)
_LARGE_NUMBER = re.compile(
    r"(?<![0-9])(?:[0-9]{5,}|[0-9]{2,3}[ .,'][0-9]{3}|[0-9](?:[ .,'][0-9]{3}){2,})(?![0-9])|"
    r"\b(?:millions?|milliards?)\b"
)
_RECORD_PAYMENT = re.compile(
    r"(?:comment |ou )?(?:enregistrer|saisir|encaisser) un paiement(?: (?:en (?:especes|liquide)|par cheque))?"
)
_ADMIN_PORTAL_ROLES = frozenset({"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "ACCOUNTANT", "SECRETARY", "STAFF"})


def _normalize(message: str) -> str:
    accent_free = "".join(
        char for char in unicodedata.normalize("NFD", message.casefold())
        if not unicodedata.combining(char)
    )
    return " ".join(accent_free.split())


def _format_gnf(amount: Decimal) -> str:
    # Toutes les valeurs sont des entiers exacts, pas de float ni d'arrondi.
    return f"{amount:,.0f}".replace(",", " ") + " GNF"


def _simulate(message: str) -> str:
    match = _SIMULATION.fullmatch(message)
    if not match:
        return _SIMULATION_SYNTAX
    # Contexte propre : une précision abaissée ailleurs dans le processus
    # ne peut pas introduire d'arrondi sur ces entiers bornés.
    with localcontext() as context:
        context.prec = 32
        fees, discount, paid = (
            Decimal(match.group(field).replace(" ", "")) for field in ("fees", "discount", "paid")
        )
        if discount > fees:
            return "Simulation refusée : la remise ne peut pas dépasser les frais fictifs."
        due = fees - discount
        balance = due - paid
        if balance < 0:
            outcome = f"Reste à payer : 0 GNF. Trop-perçu fictif : {_format_gnf(-balance)}."
        else:
            outcome = f"Reste à payer : {_format_gnf(balance)}."
        return (
            "Simulation sur montants fictifs, sans consultation ni modification d'un dossier. "
            f"Frais : {_format_gnf(fees)} ; remise : {_format_gnf(discount)} ; "
            f"net à payer : {_format_gnf(due)} ; déjà payé : {_format_gnf(paid)}. "
            f"{outcome} Ce résultat n'est pas un solde comptable réel."
        )


def answer_local(
    message: str,
    *,
    roles: Collection[str],
    can: Callable[[str], bool],
    synthetic_enabled: bool,
) -> str | None:
    """Répond uniquement pour les intentions explicitement couvertes.

    Ne renvoie ni URL, ni identifiant, ni donnée lue en base. Les menus doivent
    également être activés pour l'établissement ; les API appliquent leurs
    propres contrôles. Les autres questions restent au fournisseur existant.
    """
    if not any(char.isalnum() for char in message):
        return UNSURE_REPLY  # « ... », « ? » ou émojis seuls : rien à comprendre
    normalized = _normalize(message)
    intent = normalized.rstrip(" ?.!")

    if (distress := distress_reply(normalized)) is not None:
        return distress

    # Commandes de simulation : même les entrées invalides restent locales.
    if normalized == "simulation" or normalized.startswith("simulation "):
        # ACCOUNTANT a payments:read même s'il n'a pas fees:read dans la
        # matrice actuelle ; la simulation ne donne aucun accès au menu.
        if not (can("fees:read") or can("payments:read")):
            return _DENIED
        if not synthetic_enabled:
            return "La simulation est réservée à l'environnement déclaré synthétique."
        return _simulate(normalized)

    admin_portal = bool(_ADMIN_PORTAL_ROLES.intersection(roles))
    if intent in {"comment ajouter un etudiant", "comment ajouter un eleve", "ajouter un etudiant", "ajouter un eleve"}:
        if not admin_portal or not can("students:write") or not can("students:read"):
            return _DENIED
        return "Dans votre espace, ouvrez le menu Élèves/Étudiants s'il est visible, puis le formulaire d'ajout. Les droits et le périmètre restent contrôlés par l'application."
    if intent in {"voir les notes", "ou voir les notes", "comment voir les notes"}:
        if not can("grades:read") or not (admin_portal or "TEACHER" in roles):
            return _DENIED
        return "Ouvrez le menu Notes de votre espace s'il est visible. L'application n'affiche que les données autorisées."
    if intent in {"voir les absences du jour", "voir les presences", "ou voir les absences"}:
        if not can("attendance:read") or not (admin_portal or "TEACHER" in roles or "DEPARTMENT_HEAD" in roles):
            return _DENIED
        return "Ouvrez le menu Présences de votre espace s'il est visible, puis consultez les données autorisées du jour. Je ne fournis aucun chiffre sans source vérifiée."
    if intent in {"voir les paiements", "voir les frais", "ou voir les finances", "ou voir les paiements"}:
        if not admin_portal or not can("fees:read"):
            return _DENIED
        return "Ouvrez le menu Finances de votre espace s'il est visible. Le module affiche les montants selon vos droits ; l'assistant ne fournit aucun solde réel."
    if _RECORD_PAYMENT.fullmatch(intent):
        # FINAL99 V2-012 : parcours réel de l'écran (Finances.tsx, InvoiceList.tsx,
        # PaymentDialog.tsx), réservé aux rôles qui peuvent encaisser.
        if not admin_portal or not can("payments:write"):
            return _FINANCE_DENIED
        return (
            "Ouvrez le menu Finances, onglet Factures. Sur la ligne de la facture non soldée, "
            "cliquez sur l'icône de reçu « Enregistrer paiement », puis indiquez le montant "
            "(partiel ou total) et le mode de paiement, et validez avec « Enregistrer le paiement ». "
            "Le statut de la facture se met à jour ; un trop-perçu est refusé."
        )
    if intent in {"contacter l'administration", "contacter ladministration", "comment contacter l'administration"}:
        return "Contactez l'administration de votre établissement via les coordonnées officielles mises à votre disposition. Ne communiquez pas de données sensibles dans le chat."

    if (guide := guide_reply(normalized)) is not None:
        return guide

    # Demandes financières/statistiques non couvertes : pas de calcul LLM et
    # pas de valeur fictive présentée comme une donnée métier.
    if _FINANCIAL_INTENT.search(normalized) or _NUMERIC_FEE.search(normalized) or (
        _FINANCE_QUALIFIER.search(normalized) and _MONETARY_CONTEXT.search(normalized)
    ):
        return _FINANCE_GUIDE if can("fees:read") else _FINANCE_DENIED
    if _STATS_QUERY.search(normalized) and _SCHOOL_DATA.search(normalized):
        return _STATS_GUIDE
    if _CALCULATION.search(normalized) and _LARGE_NUMBER.search(normalized):
        return _NO_CALCULATION
    return None
