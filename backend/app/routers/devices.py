from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import exigir_nivel_admin, get_current_user, get_device_membership, get_publicador_comando
from app.models import Device, DeviceMember, LogComando, User
from app.schemas import CriarDeviceRequest, ComandoRequest, DeviceCriadoResponse, DeviceResponse
from app.security import gerar_device_id, gerar_device_secret, hash_device_secret

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.post("", response_model=DeviceCriadoResponse, status_code=status.HTTP_201_CREATED)
def criar_device(
    dados: CriarDeviceRequest,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    device_id = gerar_device_id()
    device_secret = gerar_device_secret()
    device = Device(
        device_id=device_id,
        device_secret_hash=hash_device_secret(device_secret),
        owner_user_id=usuario.id,
        apelido=dados.apelido,
    )
    db.add(device)
    db.add(DeviceMember(device_id=device_id, user_id=usuario.id, nivel="admin"))
    db.commit()
    return DeviceCriadoResponse(device_id=device_id, device_secret=device_secret, apelido=dados.apelido)


@router.get("", response_model=list[DeviceResponse])
def listar_devices(usuario: User = Depends(get_current_user), db: Session = Depends(get_db)):
    membros = db.query(DeviceMember).filter(DeviceMember.user_id == usuario.id).all()
    resultado = []
    for membro in membros:
        device = db.get(Device, membro.device_id)
        resultado.append(DeviceResponse(
            device_id=device.device_id,
            apelido=device.apelido,
            nivel=membro.nivel,
            ultimo_visto_em=device.ultimo_visto_em,
        ))
    return resultado


@router.post("/{device_id}/comando")
def enviar_comando(
    device_id: str,
    dados: ComandoRequest,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    publicar: Callable[[str, dict], None] = Depends(get_publicador_comando),
):
    membro = get_device_membership(device_id, usuario, db)
    exigir_nivel_admin(membro)

    # Publish MQTT command with error handling
    try:
        publicar(device_id, {"tipo": "rele", "rele": dados.rele, "acao": dados.acao})
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Falha ao publicar comando via MQTT: {e}")

    # Log command with graceful failure (physical command was already sent)
    try:
        db.add(LogComando(device_id=device_id, user_id=usuario.id, rele=dados.rele, acao=dados.acao))
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[AUDITORIA] Falha ao registrar log_comandos para device {device_id}: {e}")

    return {"sucesso": True}
