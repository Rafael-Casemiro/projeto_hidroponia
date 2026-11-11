from typing import Callable

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Device, DeviceMember, User
from app.security import decodificar_token_acesso, verificar_device_secret


def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token ausente ou mal formatado.")
    token = authorization.removeprefix("Bearer ").strip()
    user_id = decodificar_token_acesso(token)
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token inválido ou expirado.")
    usuario = db.get(User, user_id)
    if usuario is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário não encontrado.")
    return usuario


def get_device_membership(device_id: str, usuario: User, db: Session) -> DeviceMember:
    membro = (
        db.query(DeviceMember)
        .filter(DeviceMember.device_id == device_id, DeviceMember.user_id == usuario.id)
        .first()
    )
    if membro is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Você não tem acesso a este dispositivo.")
    return membro


def exigir_nivel_admin(membro: DeviceMember) -> None:
    if membro.nivel != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operação restrita a administradores do dispositivo.")


def autenticar_dispositivo(
    x_device_id: str = Header(...),
    x_device_secret: str = Header(...),
    db: Session = Depends(get_db),
) -> Device:
    device = db.get(Device, x_device_id)
    if device is None or not verificar_device_secret(x_device_secret, device.device_secret_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciais de dispositivo inválidas.")
    return device


from app import conexoes
from app.mqtt_client import (
    publicar_comando as _publicar_comando_mqtt,
    publicar_configuracao_modo as _publicar_configuracao_modo_real,
    publicar_configuracao_setpoints as _publicar_configuracao_setpoints_real,
)


def _publicar_comando_real(device_id: str, payload: dict) -> None:
    """Migração MQTT → WebSocket: placa conectada pelo WebSocket recebe por
    ele; as demais (firmware antigo) continuam recebendo pelo MQTT."""
    if conexoes.enviar(device_id, payload):
        return
    _publicar_comando_mqtt(device_id, payload)


def get_publicador_comando() -> Callable[[str, dict], None]:
    return _publicar_comando_real


def get_publicador_configuracao_setpoints() -> Callable[[str, dict], None]:
    return _publicar_configuracao_setpoints_real


def get_publicador_configuracao_modo() -> Callable[[str, dict], None]:
    return _publicar_configuracao_modo_real
