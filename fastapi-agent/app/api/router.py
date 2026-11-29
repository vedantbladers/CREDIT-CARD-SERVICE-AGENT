from fastapi import APIRouter
from app.api.accounts import router as accounts_router
from app.api.chat import router as chat_router
from app.api.escalations import router as escalations_router
from app.api.health import router as health_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(chat_router)
api_router.include_router(accounts_router)
api_router.include_router(escalations_router)

