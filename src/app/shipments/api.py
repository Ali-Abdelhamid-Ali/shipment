from enum import StrEnum
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel


class ShipmentStatus(StrEnum):
    PENDING = "pending"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"


class ShipmentSummary(BaseModel):
    id: UUID
    owner_id: UUID
    status: ShipmentStatus


router = APIRouter(prefix="/shipments", tags=["shipments"])
