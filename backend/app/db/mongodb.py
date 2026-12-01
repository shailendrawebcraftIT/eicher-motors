from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING

from app.core.config import get_settings

settings = get_settings()
client = AsyncIOMotorClient(settings.database_url)
db = client[settings.database_name]


async def get_db():
    return db


async def init_indexes() -> None:
    await db.users.create_index([('email', ASCENDING)], unique=True)
    await db.original_maps.create_index([('created_at', ASCENDING)])
    await db.uploaded_maps.create_index([('created_at', ASCENDING)])
    await db.validation_results.create_index([('user_id', ASCENDING), ('created_at', ASCENDING)])
    await db.drawings.create_index([('created_at', ASCENDING)])
