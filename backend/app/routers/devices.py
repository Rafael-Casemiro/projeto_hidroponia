import json
from typing import Callable
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import (
    autenticar_dispositivo,
    exigir_nivel_admin,
    get_current_user,
    get_device_membership,
    get_publicador_comando,
    get_publicador_configuracao_modo,
    get_publicador_configuracao_setpoints,
)
from app.models import Device, DeviceEstado, DeviceInvite, DeviceMember, Leitura, LogComando, User
from app.schemas import (
    CriarDeviceRequest,
    ComandoRequest,
    ConfiguracaoResponse,
    ConvidarMembroRequest,
    ConvidarMembroResponse,
    DeviceCriadoResponse,
    DeviceResponse,
    EstadoResponse,
    LeituraResponse,
    MembroResponse,
    TelemetriaRequest,
    ModoOperacaoRequest,
    SetpointsRequest,
)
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


@router.get("/{device_id}/membros", response_model=list[MembroResponse])
def listar_membros(
    device_id: str,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_device_membership(device_id, usuario, db)
    membros = db.query(DeviceMember).filter(DeviceMember.device_id == device_id).all()
    resultado = []
    for membro in membros:
        pessoa = db.get(User, membro.user_id)
        resultado.append(MembroResponse(
            user_id=pessoa.id, nome=pessoa.nome, email=pessoa.email, nivel=membro.nivel,
        ))
    return resultado


@router.post("/{device_id}/membros", response_model=ConvidarMembroResponse, status_code=status.HTTP_201_CREATED)
def convidar_membro(
    device_id: str,
    dados: ConvidarMembroRequest,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membro_atual = get_device_membership(device_id, usuario, db)
    exigir_nivel_admin(membro_atual)

    convidado = db.query(User).filter(User.email == dados.email).first()

    if convidado is not None:
        ja_membro = (
            db.query(DeviceMember)
            .filter(DeviceMember.device_id == device_id, DeviceMember.user_id == convidado.id)
            .first()
        )
        if ja_membro is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Este e-mail já tem acesso ao dispositivo.")
        db.add(DeviceMember(device_id=device_id, user_id=convidado.id, nivel="visualizador"))
        db.commit()
        return ConvidarMembroResponse(
            status="membro_adicionado",
            membro=MembroResponse(
                user_id=convidado.id, nome=convidado.nome, email=convidado.email, nivel="visualizador",
            ),
        )

    convite_existente = (
        db.query(DeviceInvite)
        .filter(DeviceInvite.device_id == device_id, DeviceInvite.email == dados.email)
        .first()
    )
    if convite_existente is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Já existe um convite pendente para este e-mail.")

    db.add(DeviceInvite(device_id=device_id, email=dados.email))
    db.commit()
    return ConvidarMembroResponse(status="convite_pendente")


@router.delete("/{device_id}/membros/{user_id}")
def remover_membro(
    device_id: str,
    user_id: int,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membro_atual = get_device_membership(device_id, usuario, db)
    exigir_nivel_admin(membro_atual)

    alvo = (
        db.query(DeviceMember)
        .filter(DeviceMember.device_id == device_id, DeviceMember.user_id == user_id)
        .first()
    )
    if alvo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Membro não encontrado.")
    if alvo.nivel == "admin":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Não é possível remover um administrador do dispositivo.")

    db.delete(alvo)
    db.commit()
    return {"sucesso": True}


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
    if _modo_operacao_atual(db, device_id) == "AUTOMATICO":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Dispositivo em modo AUTOMÁTICO: mude para MANUAL para acionar os relés.",
        )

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


@router.post("/{device_id}/telemetria", status_code=status.HTTP_201_CREATED)
def receber_telemetria(
    device_id: str,
    dados: TelemetriaRequest,
    device: Device = Depends(autenticar_dispositivo),
    db: Session = Depends(get_db),
):
    if device.device_id != device_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credenciais não correspondem ao dispositivo da URL.")
    leitura = Leitura(device_id=device_id, **dados.model_dump())
    db.add(leitura)
    device.ultimo_visto_em = datetime.now(timezone.utc)
    db.commit()
    return {"sucesso": True}


@router.get("/{device_id}/leituras", response_model=list[LeituraResponse])
def listar_leituras(
    device_id: str,
    limite: int = Query(50, ge=1, le=500),
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_device_membership(device_id, usuario, db)
    return (
        db.query(Leitura)
        .filter(Leitura.device_id == device_id)
        .order_by(Leitura.timestamp.desc())
        .limit(limite)
        .all()
    )


_PADRAO_SETPOINTS = {"ph_min": 5.5, "ph_max": 6.5, "ce_alvo": 2.0, "intervalo_bomba": 15}
_PADRAO_MODO_OPERACAO = "MANUAL"


def _modo_operacao_atual(db: Session, device_id: str) -> str:
    """Modo pedido pelo painel (última entrada em log_comandos). Sem nenhuma
    troca registrada ainda, usa o que o próprio dispositivo reportou e, por
    último, o padrão do firmware."""
    ultimo_modo = (
        db.query(LogComando)
        .filter(LogComando.device_id == device_id, LogComando.rele == "modo_operacao")
        .order_by(LogComando.timestamp.desc())
        .first()
    )
    if ultimo_modo is not None:
        return ultimo_modo.acao
    estado = db.get(DeviceEstado, device_id)
    if estado is not None and estado.modo is not None:
        return estado.modo
    return _PADRAO_MODO_OPERACAO


@router.get("/{device_id}/estado", response_model=EstadoResponse)
def obter_estado(
    device_id: str,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Estado real reportado pela placa (modo, relés, online/offline) — o
    painel usa isto para mostrar o que está de fato ligado, inclusive o que
    a automação acionou sozinha."""
    get_device_membership(device_id, usuario, db)
    estado = db.get(DeviceEstado, device_id)
    if estado is None:
        return EstadoResponse(modo=None, reles=None, online=None, atualizado_em=None)
    return EstadoResponse(
        modo=estado.modo,
        reles=json.loads(estado.reles) if estado.reles else None,
        online=estado.online,
        atualizado_em=estado.estado_em,
    )


@router.get("/{device_id}/configuracao", response_model=ConfiguracaoResponse)
def obter_configuracao(
    device_id: str,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retorna os setpoints/modo_operacao atuais do dispositivo.

    Não há uma tabela dedicada a "configuração atual" — reaproveita
    log_comandos (já grava cada mudança como auditoria) buscando a entrada
    mais recente de cada tipo. Sem entradas ainda, cai nos mesmos valores
    padrão que o firmware usa (ver firmware/app/storage.py).
    """
    get_device_membership(device_id, usuario, db)

    setpoints = dict(_PADRAO_SETPOINTS)
    ultimo_setpoints = (
        db.query(LogComando)
        .filter(LogComando.device_id == device_id, LogComando.rele == "setpoints")
        .order_by(LogComando.timestamp.desc())
        .first()
    )
    if ultimo_setpoints is not None:
        try:
            payload = json.loads(ultimo_setpoints.acao)
            setpoints["ph_min"] = payload["ph_min"]
            setpoints["ph_max"] = payload["ph_max"]
            setpoints["ce_alvo"] = payload["ce_alvo"]
            setpoints["intervalo_bomba"] = payload["intervalo_bomba"]
        except (ValueError, KeyError):
            pass

    return ConfiguracaoResponse(**setpoints, modo_operacao=_modo_operacao_atual(db, device_id))


@router.post("/{device_id}/setpoints")
def enviar_setpoints(
    device_id: str,
    dados: SetpointsRequest,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    publicar: Callable[[str, dict], None] = Depends(get_publicador_comando),
    publicar_configuracao: Callable[[str, dict], None] = Depends(get_publicador_configuracao_setpoints),
):
    membro = get_device_membership(device_id, usuario, db)
    exigir_nivel_admin(membro)
    payload = {
        "tipo": "setpoints",
        "ph_min": dados.ph_min,
        "ph_max": dados.ph_max,
        "ce_alvo": dados.ce_alvo,
        "intervalo_bomba": dados.intervalo_bomba,
    }

    # Publish MQTT command with error handling
    try:
        publicar(device_id, payload)
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Falha ao publicar comando via MQTT: {e}")

    # Publica versão retida para sincronização no (re)connect do ESP32 —
    # best-effort: o comando físico já foi enviado acima, isso é só para o
    # dispositivo não perder o valor atual caso esteja/fique offline.
    try:
        publicar_configuracao(device_id, {
            "ph_min": dados.ph_min, "ph_max": dados.ph_max,
            "ce_alvo": dados.ce_alvo, "intervalo_bomba": dados.intervalo_bomba,
        })
    except Exception as e:
        print(f"[MQTT] Falha ao publicar configuração retida de setpoints para {device_id}: {e}")

    # Log command with graceful failure (physical command was already sent)
    try:
        db.add(LogComando(device_id=device_id, user_id=usuario.id, rele="setpoints", acao=json.dumps(payload)))
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[AUDITORIA] Falha ao registrar log_comandos para device {device_id}: {e}")

    return {"sucesso": True}


@router.post("/{device_id}/modo_operacao")
def enviar_modo_operacao(
    device_id: str,
    dados: ModoOperacaoRequest,
    usuario: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    publicar: Callable[[str, dict], None] = Depends(get_publicador_comando),
    publicar_configuracao: Callable[[str, dict], None] = Depends(get_publicador_configuracao_modo),
):
    membro = get_device_membership(device_id, usuario, db)
    exigir_nivel_admin(membro)
    if dados.modo not in ("AUTOMATICO", "MANUAL"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Modo inválido. Use AUTOMATICO ou MANUAL.")
    payload = {"tipo": "modo_operacao", "modo": dados.modo}

    # Publish MQTT command with error handling
    try:
        publicar(device_id, payload)
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Falha ao publicar comando via MQTT: {e}")

    # Publica versão retida para sincronização no (re)connect do ESP32 —
    # best-effort, mesmo raciocínio de enviar_setpoints.
    try:
        publicar_configuracao(device_id, {"modo": dados.modo})
    except Exception as e:
        print(f"[MQTT] Falha ao publicar configuração retida de modo_operacao para {device_id}: {e}")

    # Log command with graceful failure (physical command was already sent)
    try:
        db.add(LogComando(device_id=device_id, user_id=usuario.id, rele="modo_operacao", acao=dados.modo))
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[AUDITORIA] Falha ao registrar log_comandos para device {device_id}: {e}")

    return {"sucesso": True}
