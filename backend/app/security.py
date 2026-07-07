import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import get_settings

settings = get_settings()


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_senha(senha: str, senha_hash: str) -> bool:
    return bcrypt.checkpw(senha.encode("utf-8"), senha_hash.encode("utf-8"))


def gerar_device_id() -> str:
    return "dev_" + secrets.token_hex(4)


def gerar_device_secret() -> str:
    return secrets.token_hex(32)


def hash_device_secret(device_secret: str) -> str:
    return hashlib.sha256(device_secret.encode("utf-8")).hexdigest()


def verificar_device_secret(device_secret: str, device_secret_hash: str) -> bool:
    calculado = hashlib.sha256(device_secret.encode("utf-8")).hexdigest()
    return hmac.compare_digest(calculado, device_secret_hash)


def criar_token_acesso(user_id: int) -> str:
    expira_em = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": str(user_id), "exp": expira_em}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decodificar_token_acesso(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
