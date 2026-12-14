"""POST /chat — Thin web chat router delegating to chat.service."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat import service
from app.database import get_db
from app.ratelimit import limit_chat_ip
from app.routers.sos import cancel_latest_open_incident
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse, dependencies=[Depends(limit_chat_ip)])
async def chat(req: ChatRequest, db: AsyncSession = Depends(get_db)):
    if req.text.strip().upper() == "CANCEL":
        await cancel_latest_open_incident(req.chat_id, db)
        return ChatResponse(text="SOS cancelled")
    reply = await service.handle_message(
        chat_id=req.chat_id,
        text=req.text,
        lat=req.lat,
        lon=req.lon,
        channel="web",
        db=db,
        language=req.language,
    )
    return ChatResponse(text=reply.text, buttons=reply.buttons)
