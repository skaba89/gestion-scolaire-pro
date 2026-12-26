from pydantic import BaseModel, Field
from uuid import UUID
from datetime import datetime
from typing import Optional


class KioskDeviceCreate(BaseModel):
    label: str
    # Classroom badge-in feature (institutional-readiness audit, 2026-09):
    # binds this device to a specific room's door instead of the generic
    # school entrance — see KioskDevice.room_id and kiosk_scan().
    room_id: Optional[str] = None


class KioskDeviceInDB(BaseModel):
    """Never includes the token or its hash — see KioskDeviceCreated for the
    one-time plaintext token shown at creation."""
    id: UUID
    label: str
    is_active: bool
    room_id: Optional[UUID] = None
    last_used_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class KioskDeviceCreated(KioskDeviceInDB):
    """Returned only from the create endpoint. The plaintext token is never
    retrievable again after this response — only the hash is persisted."""
    token: str


class KioskScanRequest(BaseModel):
    qr_payload: str
    direction: str = "IN"  # "IN" | "OUT"
    # Scan fait hors connexion : secondes écoulées entre le scan et l'envoi (P15-L6). Une durée, pas une
    # heure : l'horloge d'une tablette mal réglée ne fausse rien. Jamais dans le futur, 24 h au plus.
    delay_seconds: int = Field(0, ge=0, le=24 * 3600)
