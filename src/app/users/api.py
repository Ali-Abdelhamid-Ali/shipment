from fastapi import APIRouter
from pydantic import BaseModel


class UserSummary(BaseModel):
    id: str
    display_name: str


router = APIRouter(prefix="/users", tags=["users"])
