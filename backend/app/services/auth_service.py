from bson import ObjectId
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.documents import user_document

settings = get_settings()


class AuthService:
    def __init__(self, db):
        self.db = db

    async def signup(self, email: str, password: str, role: str, admin_signup_key: str | None) -> dict:
        email = email.lower()
        existing = await self.db.users.find_one({'email': email})
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Email already registered')

        normalized_role = role.lower()
        if normalized_role not in {'user', 'admin'}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Role must be user or admin')

        if normalized_role == 'admin' and settings.admin_signup_key and admin_signup_key != settings.admin_signup_key:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Invalid admin signup key')

        doc = user_document(email=email, hashed_password=get_password_hash(password), role=normalized_role)
        result = await self.db.users.insert_one(doc)
        return {'id': str(result.inserted_id), 'email': email, 'role': normalized_role}

    async def login(self, email: str, password: str) -> dict:
        email = email.lower()
        user = await self.db.users.find_one({'email': email})
        if not user or not verify_password(password, user['hashed_password']):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid email or password')

        token = create_access_token(str(user['_id']))
        return {'access_token': token, 'token_type': 'bearer'}

    async def get_user_by_id(self, user_id: str):
        if not ObjectId.is_valid(user_id):
            return None
        return await self.db.users.find_one({'_id': ObjectId(user_id)})
