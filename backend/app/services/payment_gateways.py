"""
Payment Gateway Service — African Mobile Money integrations.

Supported gateways:
  - CinetPay      (agrégateur : Guinée, Côte d'Ivoire, Sénégal, Mali, Burkina Faso, Togo, Cameroun…)
  - PayTech       (agrégateur sénégalais : Wave, Orange Money, MTN)
  - Wave          (connexion directe, API Checkout, compte Wave Business)
  - Orange Money  (connexion directe, API Web Payment, compte marchand Orange)

Flow:
  1. Backend receives POST /parents/payments/create/ with method =
     CINETPAY | PAYTECH | WAVE | ORANGE_MONEY | MOBILE_MONEY
  2. Gateway.initiate() calls the 3rd-party API and returns a redirect URL
  3. Parent is redirected to the gateway checkout page
  4. Gateway posts back to our webhook when payment completes
  5. Webhook updates invoice status and creates a COMPLETED payment record
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import math
import secrets
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)


# ─── Result dataclass ─────────────────────────────────────────────────────────

@dataclass
class GatewayResult:
    """Returned by every gateway.initiate() call."""
    success: bool
    payment_url: Optional[str]
    transaction_id: str        # our internal reference (PAY-XXXXXX)
    gateway_ref: Optional[str] # gateway's own reference token
    error: Optional[str] = None
    # True quand l'issue est inconnue (délai dépassé, coupure réseau, réponse
    # illisible) : l'opérateur a peut-être accepté la demande. L'appelant ne
    # doit ni la classer en échec ni permettre une nouvelle initiation
    # (P0 Mobile Money, état UNCERTAIN).
    uncertain: bool = False


def new_transaction_id(provider: str) -> str:
    """Référence interne émise AVANT l'appel à l'opérateur (≤ 40 caractères)."""
    prefix = {"cinetpay": "CP", "paytech": "PT", "wave": "WV", "orange_money": "OM"}[provider]
    return f"{prefix}-{secrets.token_hex(8).upper()}"


class GatewayUnavailable(Exception):
    """L'opérateur n'a pas pu confirmer l'état du paiement : à réessayer."""


@dataclass
class GatewayCheck:
    """État d'un paiement lu chez l'opérateur (jamais dans la notification)."""
    status: str                # COMPLETED | PENDING | FAILED
    amount: Optional[float]
    currency: Optional[str]


FRACTIONAL_AMOUNT_ERROR = "Le montant d'un paiement Mobile Money doit être un nombre entier."


# ─── Base class ───────────────────────────────────────────────────────────────

class PaymentGateway(ABC):
    """Abstract base for all payment gateways."""

    # Nom interne (payment_initiations.provider, journal des webhooks) et
    # segment d'URL du webhook (/parents/payments/webhook/<segment>/).
    provider: str = ""
    webhook_path: str = ""

    @abstractmethod
    def initiate(
        self,
        *,
        amount: float,
        currency: str,
        invoice_id: str,
        invoice_number: str,
        student_name: str,
        tenant_name: str,
        return_url: str,
        notify_url: str,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        transaction_id: Optional[str] = None,
    ) -> GatewayResult:
        """`transaction_id` : référence déjà réservée en base ; à défaut, une
        nouvelle référence est générée (usage hors flux d'initiation)."""
        ...

    @abstractmethod
    def verify_webhook(self, payload: dict, headers: dict) -> bool:
        """Return True if the webhook payload is authentic."""
        ...


# ─── CinetPay ─────────────────────────────────────────────────────────────────

class CinetPayGateway(PaymentGateway):
    """
    CinetPay — francophone Africa's largest payment aggregator.
    Covers: CI, SN, ML, BF, TG, CM, CG, GA, NE, GW, SL, LR, GN

    Docs: https://docs.cinetpay.com/api/1.0-fr
    """

    provider = "cinetpay"
    webhook_path = "cinetpay"
    API_URL = "https://api-checkout.cinetpay.com/v2/payment"
    CHECK_URL = "https://api-checkout.cinetpay.com/v2/payment/check"

    def __init__(self, api_key: str, site_id: str, secret_key: str = ""):
        if not api_key or not site_id:
            raise ValueError("CinetPay requires api_key and site_id")
        self.api_key = api_key
        self.site_id = site_id
        self.secret_key = secret_key or ""

    def initiate(
        self,
        *,
        amount: float,
        currency: str,
        invoice_id: str,
        invoice_number: str,
        student_name: str,
        tenant_name: str,
        return_url: str,
        notify_url: str,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        transaction_id: Optional[str] = None,
    ) -> GatewayResult:
        if amount != int(amount):
            # Arrondir débiterait un autre montant que le paiement attendu.
            return GatewayResult(success=False, payment_url=None, transaction_id="",
                                 gateway_ref=None, error=FRACTIONAL_AMOUNT_ERROR)
        # CinetPay requires integer amounts
        amount_int = int(round(amount))
        # transaction_id must be unique and max 40 chars
        transaction_id = transaction_id or new_transaction_id("cinetpay")

        payload = {
            "apikey": self.api_key,
            "site_id": self.site_id,
            "transaction_id": transaction_id,
            "amount": amount_int,
            "currency": currency,
            "description": f"Frais scolaires {invoice_number} — {tenant_name}",
            "return_url": return_url,
            "notify_url": notify_url,
            "channels": "ALL",      # shows all available payment methods
            "lang": "fr",
            # Customer info (optional but improves UX)
            "customer_name": student_name[:50] if student_name else "",
            "customer_phone_number": customer_phone or "",
            "customer_email": customer_email or "",
            "metadata": invoice_id,
        }

        try:
            response = httpx.post(
                self.API_URL,
                json=payload,
                timeout=15.0,
                headers={"Content-Type": "application/json"},
            )
        except httpx.TimeoutException:
            logger.error("CinetPay timeout for invoice %s", invoice_id)
            return GatewayResult(
                success=False,
                payment_url=None,
                transaction_id=transaction_id,
                gateway_ref=None,
                error="Délai d'attente dépassé : résultat de l'opérateur inconnu.",
                uncertain=True,
            )
        except httpx.HTTPError as e:
            # Requête peut-être partie : l'issue est inconnue.
            logger.error("CinetPay transport error for invoice %s: %s", invoice_id, type(e).__name__)
            return GatewayResult(
                success=False,
                payment_url=None,
                transaction_id=transaction_id,
                gateway_ref=None,
                error="Opérateur injoignable : résultat inconnu.",
                uncertain=True,
            )
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("non-object response")
        except ValueError:
            logger.error("CinetPay unreadable response (HTTP %s)", response.status_code)
            return GatewayResult(
                success=False,
                payment_url=None,
                transaction_id=transaction_id,
                gateway_ref=None,
                error="Réponse de l'opérateur illisible : résultat inconnu.",
                uncertain=True,
            )
        logger.info("CinetPay initiate response: code=%s", data.get("code"))
        if str(data.get("code")) == "201":
            # Demande acceptée par CinetPay : sans lien de paiement exploitable,
            # l'issue reste inconnue (jamais un échec).
            body = data.get("data") if isinstance(data.get("data"), dict) else {}
            payment_url = body.get("payment_url")
            if not payment_url:
                logger.error("CinetPay accepted without payment_url")
                return GatewayResult(
                    success=False,
                    payment_url=None,
                    transaction_id=transaction_id,
                    gateway_ref=body.get("payment_token"),
                    error="Réponse de l'opérateur incomplète : résultat inconnu.",
                    uncertain=True,
                )
            return GatewayResult(
                success=True,
                payment_url=payment_url,
                transaction_id=transaction_id,
                gateway_ref=body.get("payment_token"),
            )
        # Corps complet non journalisé (peut contenir des données du payeur).
        logger.error("CinetPay refusal: code=%s HTTP %s", data.get("code"), response.status_code)
        return GatewayResult(
            success=False,
            payment_url=None,
            transaction_id=transaction_id,
            gateway_ref=None,
            error=str(data.get("message") or "Erreur CinetPay inconnue"),
            uncertain=response.status_code >= 500,
        )

    # Champs signés par l'en-tête x-token, dans l'ordre de la documentation
    # CinetPay (checkout/hmac).
    HMAC_FIELDS = (
        "cpm_site_id", "cpm_trans_id", "cpm_trans_date", "cpm_amount", "cpm_currency", "signature",
        "payment_method", "cel_phone_num", "cpm_phone_prefixe", "cpm_language", "cpm_version",
        "cpm_payment_config", "cpm_page_action", "cpm_custom", "cpm_designation", "cpm_error_message",
    )
    PENDING_CODES = {"623", "662", "663"}
    FAILED_STATUSES = {"REFUSED", "CANCELLED"}

    def verify_webhook(self, payload: dict, headers: dict) -> bool:
        """Contrôle x-token, si l'établissement a saisi sa clé secrète
        (`cinetPaySecretKey`). Défense en profondeur : dans tous les cas, seul
        check_transaction() décide du statut et du montant."""
        if not self.secret_key:
            return True
        message = "".join(str(payload.get(field) or "") for field in self.HMAC_FIELDS)
        expected = hmac.new(self.secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()
        received = str(headers.get("x-token") or "").strip().lower()
        return hmac.compare_digest(expected.encode(), received.encode())

    def check_transaction(self, transaction_id: str) -> GatewayCheck:
        """État réel du paiement. La notification CinetPay ne contient pas de
        statut (documentation checkout/notification) : l'interpréter
        classait tout vrai paiement en échec (CINETPAY-STATUS-01)."""
        try:
            response = httpx.post(self.CHECK_URL, timeout=10.0, json={
                "apikey": self.api_key, "site_id": self.site_id, "transaction_id": transaction_id,
            })
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GatewayUnavailable(f"check failed: {type(exc).__name__}") from exc
        if not isinstance(body, dict) or response.status_code >= 500:
            raise GatewayUnavailable(f"unexpected check response (HTTP {response.status_code})")

        code = str(body.get("code") or "")
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        state = str(data.get("status") or "").upper()
        if code == "00" and state == "ACCEPTED":
            try:
                amount = float(data.get("amount"))
            except (TypeError, ValueError):
                amount = None
            if amount is not None and not math.isfinite(amount):
                amount = None
            return GatewayCheck("COMPLETED", amount, str(data.get("currency") or "").upper() or None)
        if code in self.PENDING_CODES or state.startswith("WAITING"):
            return GatewayCheck("PENDING", None, None)
        if state in self.FAILED_STATUSES:
            return GatewayCheck("FAILED", None, None)
        # Identifiants refusés, code inconnu : l'état réel reste inconnu.
        raise GatewayUnavailable(f"unrecognized check answer (code={code[:20]})")

    def extract_transaction_id(self, payload: dict) -> Optional[str]:
        """Our internal transaction_id from the webhook."""
        return payload.get("cpm_trans_id") or payload.get("transaction_id")


# ─── PayTech ──────────────────────────────────────────────────────────────────

class PayTechGateway(PaymentGateway):
    """
    PayTech — Sénégalese aggregator (Wave, Orange Money, MTN, CB).
    Docs: https://paytech.sn/documentation
    """

    provider = "paytech"
    webhook_path = "paytech"
    API_URL = "https://paytech.sn/api/payment/request-payment"

    def __init__(self, api_key: str, secret_key: str, env: Optional[str] = None):
        if not api_key or not secret_key:
            raise ValueError("PayTech requires api_key and secret_key")
        self.api_key = api_key
        self.secret_key = secret_key
        if env is None:
            from app.core.config import settings
            env = settings.PAYTECH_ENV
        if env not in ("test", "prod"):
            raise ValueError("PayTech env must be 'test' or 'prod'")
        self.env = env

    def initiate(
        self,
        *,
        amount: float,
        currency: str,
        invoice_id: str,
        invoice_number: str,
        student_name: str,
        tenant_name: str,
        return_url: str,
        notify_url: str,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        transaction_id: Optional[str] = None,
    ) -> GatewayResult:
        if amount != int(amount):
            # Arrondir débiterait un autre montant que le paiement attendu.
            return GatewayResult(success=False, payment_url=None, transaction_id="",
                                 gateway_ref=None, error=FRACTIONAL_AMOUNT_ERROR)
        transaction_id = transaction_id or new_transaction_id("paytech")
        payload = {
            "item_name": f"Frais scolaires — {tenant_name}",
            "item_price": int(round(amount)),
            "currency": currency,
            "ref_command": transaction_id,
            "command_name": invoice_number,
            "success_url": return_url,
            "ipn_url": notify_url,
            "env": self.env,       # PAYTECH_ENV : "test" (bac à sable) ou "prod"
        }

        try:
            response = httpx.post(
                self.API_URL,
                json=payload,
                timeout=15.0,
                headers={
                    "API_KEY": self.api_key,
                    "API_SECRET": self.secret_key,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
        except httpx.HTTPError as e:
            logger.error("PayTech transport error for invoice %s: %s", invoice_id, type(e).__name__)
            return GatewayResult(
                success=False,
                payment_url=None,
                transaction_id=transaction_id,
                gateway_ref=None,
                error="Opérateur injoignable : résultat inconnu.",
                uncertain=True,
            )
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("non-object response")
        except ValueError:
            logger.error("PayTech unreadable response (HTTP %s)", response.status_code)
            return GatewayResult(
                success=False,
                payment_url=None,
                transaction_id=transaction_id,
                gateway_ref=None,
                error="Réponse de l'opérateur illisible : résultat inconnu.",
                uncertain=True,
            )
        if data.get("success") == 1 and data.get("token"):
            redirect = f"https://paytech.sn/payment/checkout/{data.get('token')}"
            return GatewayResult(
                success=True,
                payment_url=redirect,
                transaction_id=transaction_id,
                gateway_ref=data.get("token"),
            )
        error_msg = str(data.get("errors", "Erreur PayTech inconnue"))
        logger.error("PayTech refusal: HTTP %s", response.status_code)
        return GatewayResult(
            success=False,
            payment_url=None,
            transaction_id=transaction_id,
            gateway_ref=None,
            error=error_msg,
            # success=1 sans jeton, ou erreur serveur : la demande a pu être créée.
            uncertain=response.status_code >= 500 or data.get("success") == 1,
        )

    # Vérification IPN (F5) — documentation PayTech (docs.intech.sn, section
    # « Vérification IPN », lue le 2026-11-10) : chaque notification porte
    # `hmac_compute` = HMAC-SHA256(api_secret, "montant|ref_command|api_key").
    # L'ancien contrôle attendait un HMAC de `ref_command` seul dans un
    # en-tête `x-paytech-hash` ou un champ `hash` que PayTech n'envoie pas :
    # toute vraie notification était rejetée, aucun paiement jamais crédité.
    #
    # Le repli « api_key_sha256 / api_secret_sha256 » des exemples PayTech est
    # volontairement refusé : ces valeurs sont identiques dans chaque
    # notification, les avoir vues une fois suffit à les rejouer.
    #
    # Montant : le texte de la documentation signe `item_price`, ses exemples
    # PHP/Node `final_item_price` (prix après promotion). Les deux sont
    # acceptés ; le montant renvoyé est celui que la signature couvre, et c'est
    # lui que l'appelant compare au paiement attendu.

    @staticmethod
    def _amount_text(value) -> Optional[str]:
        """Le montant tel que PayTech l'a écrit dans le message signé."""
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        text_value = str(value).strip()
        return text_value or None

    def _signature(self, amount: str, ref_command: str) -> str:
        message = f"{amount}|{ref_command}|{self.api_key}"
        return hmac.new(self.secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()

    def verified_amount(self, payload: dict) -> Optional[float]:
        """Montant couvert par une signature `hmac_compute` valide, ou None."""
        received = str(payload.get("hmac_compute") or "").strip().lower()
        ref_command = str(payload.get("ref_command") or "")
        if not received or not ref_command:
            return None
        candidates = []
        for field in ("final_item_price", "item_price"):
            amount = self._amount_text(payload.get(field))
            if amount and amount not in candidates:
                candidates.append(amount)
        for amount in candidates:
            if hmac.compare_digest(self._signature(amount, ref_command), received):
                try:
                    return float(amount)
                except ValueError:
                    return None
        return None

    def verify_webhook(self, payload: dict, headers: dict) -> bool:
        """Notification signée par PayTech (`hmac_compute`). Aucun en-tête de
        signature n'existe chez PayTech : `headers` est ignoré."""
        return self.verified_amount(payload) is not None

    def parse_webhook_status(self, payload: dict) -> str:
        return "COMPLETED" if payload.get("type_event") == "sale_complete" else "FAILED"

    def extract_transaction_id(self, payload: dict) -> Optional[str]:
        return payload.get("ref_command")

    def extract_amount(self, payload: dict) -> Optional[float]:
        """Montant signé uniquement (voir verified_amount) : un montant non
        couvert par la signature ne doit jamais servir à créditer."""
        return self.verified_amount(payload)


# ─── Wave (connexion directe) ─────────────────────────────────────────────────

class WaveGateway(PaymentGateway):
    """
    Wave Checkout API (compte Wave Business). Documentation publique :
    https://docs.wave.com/checkout (lue le 2026-12-07).

    - Création : POST /v1/checkout/sessions, jeton porteur, montant en
      texte, `client_reference` = notre référence interne (WV-…),
      `Idempotency-Key` = la même référence (une relance ne crée pas de
      seconde session).
    - Wave ne reçoit pas d'URL de notification par requête : l'URL du webhook
      (/api/v1/parents/payments/webhook/wave/) se déclare dans le portail
      Wave Business, avec la stratégie « signature » (secret de webhook).
    - Webhook : en-tête `Wave-Signature: t=<horodatage>,v1=<hmac>` ;
      HMAC-SHA256(secret, horodatage + corps brut). Le corps signé fait foi
      (statut, montant, devise) ; une notification non signée, mal signée ou
      trop ancienne est refusée.
    """

    provider = "wave"
    webhook_path = "wave"
    API_URL = "https://api.wave.com/v1/checkout/sessions"
    # Fenêtre d'acceptation d'une signature : borne le rejeu d'une
    # notification interceptée (le crédit reste de toute façon unique).
    SIGNATURE_TOLERANCE_SECONDS = 300

    def __init__(self, api_key: str, webhook_secret: str = ""):
        if not api_key:
            raise ValueError("Wave requires api_key")
        self.api_key = api_key
        self.webhook_secret = webhook_secret or ""

    def initiate(
        self,
        *,
        amount: float,
        currency: str,
        invoice_id: str,
        invoice_number: str,
        student_name: str,
        tenant_name: str,
        return_url: str,
        notify_url: str,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        transaction_id: Optional[str] = None,
    ) -> GatewayResult:
        if amount != int(amount):
            return GatewayResult(success=False, payment_url=None, transaction_id="",
                                 gateway_ref=None, error=FRACTIONAL_AMOUNT_ERROR)
        transaction_id = transaction_id or new_transaction_id("wave")
        payload = {
            "amount": str(int(amount)),
            "currency": currency,
            "client_reference": transaction_id,
            "success_url": return_url,
            "error_url": return_url,
        }
        try:
            response = httpx.post(
                self.API_URL,
                json=payload,
                timeout=15.0,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Idempotency-Key": transaction_id,
                    "Content-Type": "application/json",
                },
            )
        except httpx.HTTPError as e:
            logger.error("Wave transport error for invoice %s: %s", invoice_id, type(e).__name__)
            return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                 gateway_ref=None, error="Opérateur injoignable : résultat inconnu.",
                                 uncertain=True)
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("non-object response")
        except ValueError:
            logger.error("Wave unreadable response (HTTP %s)", response.status_code)
            return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                 gateway_ref=None, error="Réponse de l'opérateur illisible : résultat inconnu.",
                                 uncertain=True)
        if 200 <= response.status_code < 300:
            launch_url = data.get("wave_launch_url")
            if not launch_url:
                logger.error("Wave accepted without wave_launch_url")
                return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                     gateway_ref=data.get("id"),
                                     error="Réponse de l'opérateur incomplète : résultat inconnu.",
                                     uncertain=True)
            return GatewayResult(success=True, payment_url=launch_url, transaction_id=transaction_id,
                                 gateway_ref=data.get("id"))
        # Corps complet non journalisé (peut contenir des données du payeur).
        logger.error("Wave refusal: code=%s HTTP %s", str(data.get("code"))[:60], response.status_code)
        return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                             gateway_ref=None, error=str(data.get("message") or "Erreur Wave inconnue"),
                             uncertain=response.status_code >= 500)

    # Vérification — documentation Wave Checkout (docs.wave.com/checkout, lue le
    # 2026-12-30) : lecture d'une session, recherche par `client_reference`,
    # fermeture d'une session ouverte. Non essayée en sandbox.
    def _session_call(self, method, url: str, **kwargs):
        try:
            response = method(url, timeout=8.0, headers={"Authorization": f"Bearer {self.api_key}"}, **kwargs)
        except httpx.HTTPError as exc:
            raise GatewayUnavailable(f"check failed: {type(exc).__name__}") from exc
        return response

    def _sessions(self, reference: str, session_id: str) -> list[dict]:
        if session_id:
            response = self._session_call(httpx.get, f"{self.API_URL}/{quote(session_id, safe='')}")
        else:
            response = self._session_call(httpx.get, f"{self.API_URL}/search", params={"client_reference": reference})
        try:
            body = response.json()
        except ValueError as exc:
            raise GatewayUnavailable("unreadable check response") from exc
        if response.status_code != 200 or not isinstance(body, dict):
            raise GatewayUnavailable(f"unexpected check response (HTTP {response.status_code})")
        sessions = [body] if session_id else body.get("result")
        # Introuvable ou réponse d'une autre commande : l'état reste inconnu.
        if not isinstance(sessions, list) or not sessions or any(
                not isinstance(s, dict) or s.get("client_reference") != reference for s in sessions):
            raise GatewayUnavailable("no matching checkout session")
        return sessions

    @staticmethod
    def _sessions_state(sessions: list[dict]) -> GatewayCheck:
        paid = [s for s in sessions if s.get("payment_status") == "succeeded"]
        if len(paid) > 1:
            raise GatewayUnavailable("several paid sessions for one reference")
        if paid:
            try:
                amount = float(paid[0].get("amount"))
            except (TypeError, ValueError):
                amount = None
            if amount is not None and not math.isfinite(amount):
                amount = None
            return GatewayCheck("COMPLETED", amount, str(paid[0].get("currency") or "").upper() or None)
        # Expirée sans paiement en cours : plus personne ne peut la payer. Wave ne
        # documente pas « expirée » avec « processing » : traité comme en attente.
        if all(s.get("checkout_status") == "expired" and s.get("payment_status") in (None, "cancelled")
               for s in sessions):
            return GatewayCheck("FAILED", None, None)
        return GatewayCheck("PENDING", None, None)

    def close_or_check(self, reference: str, session_id: str = "") -> GatewayCheck:
        """État de la commande, après fermeture des pages encore ouvertes. L'état est toujours relu après une fermeture : un
        paiement a pu aboutir juste avant (409 « already completed »)."""
        sessions = self._sessions(reference, session_id)
        state = self._sessions_state(sessions)
        if state.status != "PENDING":
            return state
        to_close = [s for s in sessions if s.get("checkout_status") == "open" and s.get("id")]
        if not to_close:
            return state
        for session in to_close:
            response = self._session_call(httpx.post, f"{self.API_URL}/{quote(str(session['id']), safe='')}/expire")
            if response.status_code not in (200, 409):
                raise GatewayUnavailable(f"session not closed (HTTP {response.status_code})")
        return self._sessions_state(self._sessions(reference, session_id))

    def verify_signature(self, raw_body: bytes, signature_header: Optional[str],
                         now: Optional[float] = None) -> bool:
        """Signature `Wave-Signature` du corps brut. Sans secret configuré, toute
        notification est refusée : le corps Wave est la seule source du statut."""
        if not self.webhook_secret or not signature_header:
            return False
        timestamp, signatures = None, []
        for part in signature_header.split(","):
            key, _, value = part.strip().partition("=")
            if key == "t":
                timestamp = value.strip()
            elif key == "v1" and value.strip():
                signatures.append(value.strip().lower())
        if not timestamp or not timestamp.isdigit() or not signatures:
            return False
        current = time.time() if now is None else now
        if abs(current - int(timestamp)) > self.SIGNATURE_TOLERANCE_SECONDS:
            return False
        expected = hmac.new(self.webhook_secret.encode(), timestamp.encode() + raw_body,
                            hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, candidate) for candidate in signatures)

    def verify_webhook(self, payload: dict, headers: dict) -> bool:
        """`headers` doit porter `wave-signature` et le corps brut sous `raw_body`."""
        raw_body = headers.get("raw_body")
        if not isinstance(raw_body, (bytes, bytearray)):
            return False
        return self.verify_signature(bytes(raw_body), headers.get("wave-signature"))

    @staticmethod
    def parse_event(payload: dict) -> tuple[Optional[str], str, Optional[float], Optional[str]]:
        """(référence interne, statut, montant, devise) d'un événement signé."""
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        reference = data.get("client_reference")
        reference = reference.strip() if isinstance(reference, str) and reference.strip() else None
        event_type = payload.get("type")
        if event_type == "checkout.session.completed" and data.get("payment_status") == "succeeded":
            state = "COMPLETED"
        elif event_type == "checkout.session.payment_failed":
            state = "FAILED"
        else:
            state = f"IGNORED:{str(event_type)[:40]}"
        try:
            amount = float(data.get("amount"))
            if not math.isfinite(amount):
                amount = None
        except (TypeError, ValueError):
            amount = None
        currency = str(data.get("currency") or "").upper() or None
        return reference, state, amount, currency


# ─── Orange Money (connexion directe) ─────────────────────────────────────────

class OrangeMoneyAuthError(Exception):
    """Jeton OAuth Orange refusé ou indisponible : aucune demande n'est partie."""


class OrangeMoneyGateway(PaymentGateway):
    """
    Orange Money Web Payment (compte marchand Orange Money). Documentation
    publique : https://developer.orange.com/apis/om-webpay (lue le 2026-12-07).

    - Jeton : POST /oauth/v3/token (client_credentials, identifiants de
      l'application Orange Developer), mis en cache jusqu'à expiration.
    - Création : POST /orange-money-webpay/{pays}/v1/webpayment avec la clé
      marchand ; `order_id` = notre référence interne (OM-…). Réponse :
      `payment_url`, `pay_token`, `notif_token`.
    - Notification : ne porte ni montant ni référence exploitable ; elle sert
      uniquement de déclencheur. Le statut est TOUJOURS relu chez Orange
      (POST …/transactionstatus avec order_id, montant attendu et pay_token),
      jamais déduit du corps reçu. La référence est passée dans l'URL de
      notification (`?ref=OM-…`).
    - ORANGE_MONEY_ENV=test : URL « dev » et monnaie fictive OUV d'Orange.
    """

    provider = "orange_money"
    webhook_path = "orange-money"
    TOKEN_URL = "https://api.orange.com/oauth/v3/token"
    BASE_URL = "https://api.orange.com/orange-money-webpay"
    SANDBOX_PATH = "dev"
    SANDBOX_CURRENCY = "OUV"
    SUCCESS_STATUSES = {"SUCCESS"}
    PENDING_STATUSES = {"INITIATED", "PENDING"}
    FAILED_STATUSES = {"FAILED", "EXPIRED"}

    _token_cache: dict[str, tuple[str, float]] = {}
    _token_lock = threading.Lock()

    def __init__(self, client_id: str, client_secret: str, merchant_key: str, country: str,
                 env: Optional[str] = None):
        if not (client_id and client_secret and merchant_key):
            raise ValueError("Orange Money requires client_id, client_secret and merchant_key")
        country = str(country or "").strip().lower()
        if len(country) != 2 or not country.isalpha():
            raise ValueError("Orange Money country must be a two-letter code (e.g. 'gn')")
        if env is None:
            from app.core.config import settings
            env = settings.ORANGE_MONEY_ENV
        if env not in ("test", "prod"):
            raise ValueError("Orange Money env must be 'test' or 'prod'")
        self.client_id = client_id
        self.client_secret = client_secret
        self.merchant_key = merchant_key
        self.country = country
        self.env = env

    @property
    def _path(self) -> str:
        return self.SANDBOX_PATH if self.env == "test" else self.country

    def _api_currency(self, currency: str) -> str:
        return self.SANDBOX_CURRENCY if self.env == "test" else currency

    def _access_token(self) -> str:
        cache_key = hashlib.sha256(f"{self.client_id}:{self.client_secret}".encode()).hexdigest()
        with self._token_lock:
            cached = self._token_cache.get(cache_key)
            if cached and cached[1] > time.monotonic():
                return cached[0]
        try:
            response = httpx.post(self.TOKEN_URL, timeout=10.0, auth=(self.client_id, self.client_secret),
                                  data={"grant_type": "client_credentials"},
                                  headers={"Accept": "application/json"})
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OrangeMoneyAuthError(type(exc).__name__) from exc
        token = body.get("access_token") if isinstance(body, dict) else None
        if response.status_code != 200 or not token:
            raise OrangeMoneyAuthError(f"HTTP {response.status_code}")
        try:
            lifetime = max(60, int(body.get("expires_in") or 3600) - 60)
        except (TypeError, ValueError):
            lifetime = 3540
        with self._token_lock:
            self._token_cache[cache_key] = (token, time.monotonic() + lifetime)
        return token

    def initiate(
        self,
        *,
        amount: float,
        currency: str,
        invoice_id: str,
        invoice_number: str,
        student_name: str,
        tenant_name: str,
        return_url: str,
        notify_url: str,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        transaction_id: Optional[str] = None,
    ) -> GatewayResult:
        if amount != int(amount):
            return GatewayResult(success=False, payment_url=None, transaction_id="",
                                 gateway_ref=None, error=FRACTIONAL_AMOUNT_ERROR)
        transaction_id = transaction_id or new_transaction_id("orange_money")
        try:
            token = self._access_token()
        except OrangeMoneyAuthError as exc:
            # Aucune demande de paiement n'a été envoyée : échec certain.
            logger.error("Orange Money token unavailable for invoice %s: %s", invoice_id, exc)
            return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                 gateway_ref=None, error="Authentification Orange Money impossible.")
        payload = {
            "merchant_key": self.merchant_key,
            "currency": self._api_currency(currency),
            "order_id": transaction_id,
            "amount": int(amount),
            "return_url": return_url,
            "cancel_url": return_url,
            # La notification Orange ne contient pas order_id : la référence
            # interne voyage dans l'URL (sans donnée personnelle).
            "notif_url": f"{notify_url}{'&' if '?' in notify_url else '?'}ref={transaction_id}",
            "lang": "fr",
            "reference": (tenant_name or "Frais scolaires")[:30],
        }
        try:
            response = httpx.post(
                f"{self.BASE_URL}/{self._path}/v1/webpayment",
                json=payload,
                timeout=15.0,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                         "Content-Type": "application/json"},
            )
        except httpx.HTTPError as e:
            logger.error("Orange Money transport error for invoice %s: %s", invoice_id, type(e).__name__)
            return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                 gateway_ref=None, error="Opérateur injoignable : résultat inconnu.",
                                 uncertain=True)
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("non-object response")
        except ValueError:
            logger.error("Orange Money unreadable response (HTTP %s)", response.status_code)
            return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                 gateway_ref=None, error="Réponse de l'opérateur illisible : résultat inconnu.",
                                 uncertain=True)
        if 200 <= response.status_code < 300:
            if not (data.get("payment_url") and data.get("pay_token")):
                logger.error("Orange Money accepted without payment_url or pay_token")
                return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                                     gateway_ref=data.get("pay_token"),
                                     error="Réponse de l'opérateur incomplète : résultat inconnu.",
                                     uncertain=True)
            return GatewayResult(success=True, payment_url=data["payment_url"], transaction_id=transaction_id,
                                 gateway_ref=data["pay_token"])
        logger.error("Orange Money refusal: HTTP %s", response.status_code)
        return GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                             gateway_ref=None,
                             error=str(data.get("message") or data.get("description") or "Erreur Orange Money inconnue"),
                             uncertain=response.status_code >= 500)

    def check_transaction(self, order_id: str, amount: float, pay_token: str) -> GatewayCheck:
        """Statut lu chez Orange pour (commande, montant attendu, pay_token).
        COMPLETED porte le montant attendu : Orange l'a confirmé pour cette
        commande. Devise : celle du paiement, vérifiée par l'appelant."""
        if not pay_token:
            raise GatewayUnavailable("pay_token inconnu")
        try:
            token = self._access_token()
            response = httpx.post(
                f"{self.BASE_URL}/{self._path}/v1/transactionstatus",
                json={"order_id": order_id, "amount": int(amount), "pay_token": pay_token},
                timeout=10.0,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                         "Content-Type": "application/json"},
            )
            body = response.json()
        except (OrangeMoneyAuthError, httpx.HTTPError, ValueError) as exc:
            raise GatewayUnavailable(f"check failed: {type(exc).__name__}") from exc
        if not isinstance(body, dict) or response.status_code >= 300:
            raise GatewayUnavailable(f"unexpected check response (HTTP {response.status_code})")
        state = str(body.get("status") or "").upper()
        if state in self.SUCCESS_STATUSES:
            return GatewayCheck("COMPLETED", float(amount), None)
        if state in self.PENDING_STATUSES:
            return GatewayCheck("PENDING", None, None)
        if state in self.FAILED_STATUSES:
            return GatewayCheck("FAILED", None, None)
        raise GatewayUnavailable(f"unrecognized check answer (status={state[:20]})")

    def verify_webhook(self, payload: dict, headers: dict) -> bool:
        """La notification Orange n'est jamais crue : seul check_transaction()
        décide. Toujours vrai, comme CinetPay sans clé secrète."""
        return True


# ─── Factory ──────────────────────────────────────────────────────────────────

def get_gateway(method: str, tenant_settings: dict) -> Optional[PaymentGateway]:
    """
    Factory — resolve the correct gateway from the payment method string
    and the tenant's stored settings.

    tenant_settings is the JSONB 'settings' column from the tenants table.
    """
    method_upper = method.upper()

    if method_upper == "CINETPAY":
        api_key = tenant_settings.get("cinetPayApiKey", "")
        site_id = tenant_settings.get("cinetPaySiteId", "")
        if api_key and site_id:
            return CinetPayGateway(api_key=api_key, site_id=site_id)
        logger.warning("CinetPay credentials not configured for this tenant")
        return None

    if method_upper == "MOBILE_MONEY":
        # MOBILE_MONEY is a business method, not a provider.  A tenant can
        # explicitly select its provider; otherwise prefer CinetPay because it
        # supports Guinea, then PayTech, then the direct Orange Money and Wave
        # connections.
        preferred = str(tenant_settings.get("mobileMoneyGateway", "")).upper()
        if preferred in ("CINETPAY", "PAYTECH", "WAVE", "ORANGE_MONEY"):
            return get_gateway(preferred, tenant_settings)

        if tenant_settings.get("cinetPayApiKey") and tenant_settings.get("cinetPaySiteId"):
            return CinetPayGateway(
                api_key=tenant_settings["cinetPayApiKey"],
                site_id=tenant_settings["cinetPaySiteId"],
            )
        if tenant_settings.get("paytechApiKey") and tenant_settings.get("paytechSecretKey"):
            return PayTechGateway(
                api_key=tenant_settings["paytechApiKey"],
                secret_key=tenant_settings["paytechSecretKey"],
            )
        # Connexions directes, si l'établissement n'a configuré qu'elles.
        for direct in ("ORANGE_MONEY", "WAVE"):
            gateway = get_gateway(direct, tenant_settings)
            if gateway is not None:
                return gateway
        logger.warning("No Mobile Money gateway configured for this tenant")
        return None

    if method_upper == "PAYTECH":
        api_key = tenant_settings.get("paytechApiKey", "")
        secret_key = tenant_settings.get("paytechSecretKey", "")
        if api_key and secret_key:
            return PayTechGateway(api_key=api_key, secret_key=secret_key)
        logger.warning("PayTech credentials not configured for this tenant")
        return None

    if method_upper == "WAVE":
        from app.core.config import settings
        if not settings.WAVE_ENABLED:
            logger.warning("Wave is disabled on this platform (WAVE_ENABLED=false)")
            return None
        api_key = tenant_settings.get("waveApiKey", "")
        webhook_secret = tenant_settings.get("waveWebhookSecret", "")
        if api_key and webhook_secret:
            return WaveGateway(api_key=api_key, webhook_secret=webhook_secret)
        logger.warning("Wave credentials not configured for this tenant")
        return None

    if method_upper == "ORANGE_MONEY":
        client_id = tenant_settings.get("orangeMoneyClientId", "")
        client_secret = tenant_settings.get("orangeMoneyClientSecret", "")
        merchant_key = tenant_settings.get("orangeMoneyMerchantKey", "")
        country = tenant_settings.get("orangeMoneyCountry", "")
        if client_id and client_secret and merchant_key and country:
            try:
                return OrangeMoneyGateway(client_id=client_id, client_secret=client_secret,
                                          merchant_key=merchant_key, country=country)
            except ValueError as exc:
                logger.warning("Orange Money misconfigured for this tenant: %s", exc)
                return None
        logger.warning("Orange Money credentials not configured for this tenant")
        return None

    return None
