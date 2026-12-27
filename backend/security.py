import os
from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from sqlalchemy import select
from .db import User, Session

hasher = PasswordHasher()
def secret():
    value = os.getenv("JWT_SECRET")
    if not value:
        raise RuntimeError("Set JWT_SECRET before starting the server")
    return value
def token(user_id):
    return jwt.encode({"sub": user_id, "exp": datetime.now(timezone.utc)+timedelta(hours=12)}, secret(), algorithm="HS256")
def identify(value):
    try:
        sub = jwt.decode(value, secret(), algorithms=["HS256"])["sub"]
        with Session() as db:
            if not db.get(User, sub):
                raise ValueError("Unknown user")
        return sub
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Invalid or expired bearer token")
def verify_password(stored, password):
    try:
        return hasher.verify(stored, password)
    except VerificationError:
        return False
