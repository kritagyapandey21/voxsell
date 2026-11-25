"""Import every model so `Base.metadata` is complete (Alembic relies on this)."""
from app.models.base import Base
from app.models.booking import Appointment, AvailabilitySlot
from app.models.calls import Call, CallStatus, CallTurn
from app.models.crm import Contact, Deal, Lead, LeadStage, Note, Task
from app.models.knowledge import EMBEDDING_DIM, KbChunk, KbDocument
from app.models.tenant import Tenant, User, UserRole

__all__ = [
    "Base", "Tenant", "User", "UserRole",
    "Lead", "LeadStage", "Contact", "Deal", "Note", "Task",
    "Call", "CallStatus", "CallTurn",
    "AvailabilitySlot", "Appointment",
    "KbDocument", "KbChunk", "EMBEDDING_DIM",
]
