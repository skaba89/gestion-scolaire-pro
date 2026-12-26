from typing import Optional, Any, Dict
from pydantic import BaseModel, UUID4
from datetime import datetime

class AuditLogBase(BaseModel):
    action: str
    severity: Optional[str] = "INFO"
    resource_type: str
    resource_id: Optional[str] = None
    details: Optional[Dict[str, Any]] = None

class AuditLogCreate(AuditLogBase):
    pass

class AuditLog(AuditLogBase):
    id: UUID4
    tenant_id: UUID4
    # Texte libre en base : une borne (« kiosk:<id> ») ou un formulaire public (« public ») n'est pas un compte.
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    user_email: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True
