"""
Payment Gateway Service — African Mobile Money integrations.

Supported gateways:
  - CinetPay  (Côte d'Ivoire, Sénégal, Mali, Burkina Faso, Togo, Cameroun, Congo)
  - PayTech   (Sénégal — Wave, Orange Money, MTN via PayTech aggregator)

Flow:
  1. Backend receives POST /parents/payments/create/ with method = CINETPAY | PAYTECH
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
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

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
    prefix = {"cinetpay": "CP", "paytech": "PT"}[provider]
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
        # supports Guinea, then retain PayTech as a configured fallback.
        preferred = str(tenant_settings.get("mobileMoneyGateway", "")).upper()
        if preferred in ("CINETPAY", "PAYTECH"):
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
        logger.warning("No Mobile Money gateway configured for this tenant")
        return None

    if method_upper == "PAYTECH":
        api_key = tenant_settings.get("paytechApiKey", "")
        secret_key = tenant_settings.get("paytechSecretKey", "")
        if api_key and secret_key:
            return PayTechGateway(api_key=api_key, secret_key=secret_key)
        logger.warning("PayTech credentials not configured for this tenant")
        return None

    return None
