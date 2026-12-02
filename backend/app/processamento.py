"""Gravação do que a placa reporta (telemetria, estado, online/offline) e
leitura da configuração em vigor, usado pelo canal WebSocket das placas."""
import json
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models import Device, DeviceEstado, EventoRele, Leitura, LogComando
from app.schemas import EstadoReportado, TelemetriaRequest

PADRAO_SETPOINTS = {"ph_min": 5.5, "ph_max": 6.5, "ce_min": 1.2, "ce_max": 2.0, "intervalo_bomba": 15}
PADRAO_MODO_OPERACAO = "MANUAL"


def _validar(modelo: type[BaseModel], payload: bytes | str | dict) -> BaseModel:
    """Aceita o dict já decodificado pelo WebSocket ou o JSON cru."""
    if isinstance(payload, dict):
        return modelo.model_validate(payload)
    return modelo.model_validate_json(payload)


def nova_leitura(device_id: str, dados: TelemetriaRequest) -> Leitura:
    """Leitura com o horário em que foi feita: agora, ou agora menos o
    atraso informado pela placa para leituras guardadas durante uma queda."""
    agora = datetime.now(timezone.utc)
    momento = agora - timedelta(seconds=dados.atraso_s) if dados.atraso_s else agora
    return Leitura(device_id=device_id, timestamp=momento, **dados.model_dump(exclude={"atraso_s"}))


def processar_telemetria(db: Session, device_id: str, payload: bytes | str | dict) -> None:
    try:
        dados = _validar(TelemetriaRequest, payload)
    except Exception as e:
        print(f"[DISPOSITIVO] Telemetria com payload inválido de {device_id}: {e}")
        return
    device = db.get(Device, device_id)
    if device is None:
        print(f"[DISPOSITIVO] Telemetria recebida de device desconhecido: {device_id}")
        return
    db.add(nova_leitura(device_id, dados))
    device.ultimo_visto_em = datetime.now(timezone.utc)
    db.commit()


def _obter_ou_criar_estado(db: Session, device_id: str) -> DeviceEstado | None:
    """DeviceEstado do dispositivo, criando a linha na primeira mensagem.
    None se o device_id não existe (mesma regra da telemetria)."""
    if db.get(Device, device_id) is None:
        print(f"[DISPOSITIVO] Estado/status recebido de device desconhecido: {device_id}")
        return None
    estado = db.get(DeviceEstado, device_id)
    if estado is None:
        estado = DeviceEstado(device_id=device_id)
        db.add(estado)
    return estado


def _registrar_eventos_reles(db: Session, device_id: str, reles_anteriores: str | None, dados: EstadoReportado) -> None:
    """Um EventoRele por relé que mudou desde o último estado gravado. Sem
    estado anterior (primeira mensagem da placa) não há com o que comparar."""
    if not reles_anteriores:
        return
    try:
        anteriores = json.loads(reles_anteriores)
    except ValueError:
        return
    for rele, ligado in dados.reles.items():
        if rele in anteriores and anteriores[rele] != ligado:
            db.add(EventoRele(device_id=device_id, rele=rele, ligado=ligado,
                              modo=dados.modo, origem=dados.origem))


def processar_estado(db: Session, device_id: str, payload: bytes | str | dict) -> None:
    """Grava o modo e os relés reportados pela placa.

    É o estado real da placa (inclui o que a automação ligou/desligou
    sozinha), diferente da configuração pedida pelo painel."""
    try:
        dados = _validar(EstadoReportado, payload)
    except Exception as e:
        print(f"[DISPOSITIVO] Estado com payload inválido de {device_id}: {e}")
        return
    estado = _obter_ou_criar_estado(db, device_id)
    if estado is None:
        return
    _registrar_eventos_reles(db, device_id, estado.reles, dados)
    estado.modo = dados.modo
    estado.reles = json.dumps(dados.reles)
    estado.estado_em = datetime.now(timezone.utc)
    db.commit()


def marcar_online(db: Session, device_id: str, online: bool) -> None:
    estado = _obter_ou_criar_estado(db, device_id)
    if estado is None:
        return
    estado.online = online
    estado.status_em = datetime.now(timezone.utc)
    db.commit()


def processar_status(db: Session, device_id: str, payload: bytes) -> None:
    """Grava online/offline publicado pela placa ("online" no
    connect, "offline" pelo Last Will quando a conexão cai)."""
    texto = payload.decode("utf-8", "replace").strip()
    if texto not in ("online", "offline"):
        print(f"[DISPOSITIVO] Status inválido de {device_id}: {texto!r}")
        return
    marcar_online(db, device_id, texto == "online")


def marcar_todos_offline(db: Session) -> None:
    """No startup não há nenhuma conexão WebSocket aberta: o online gravado
    antes de um redeploy/reinício não vale mais."""
    db.query(DeviceEstado).filter(DeviceEstado.online.is_(True)).update({"online": False})
    db.commit()


def _ultimo_log(db: Session, device_id: str, tipo: str) -> LogComando | None:
    return (
        db.query(LogComando)
        .filter(LogComando.device_id == device_id, LogComando.rele == tipo)
        # id desempata registros com o mesmo horário (mudanças em sequência rápida)
        .order_by(LogComando.timestamp.desc(), LogComando.id.desc())
        .first()
    )


def setpoints_configurados(db: Session, device_id: str) -> dict | None:
    """Últimos setpoints pedidos pelo painel (log_comandos já grava cada
    mudança como auditoria). None se nunca foram alterados."""
    ultimo = _ultimo_log(db, device_id, "setpoints")
    if ultimo is None:
        return None
    try:
        payload = json.loads(ultimo.acao)
        if "ce_min" not in payload and "ce_alvo" in payload:
            # Registro de antes da faixa de CE: o painel mostrava 0 até ce_alvo.
            payload["ce_min"], payload["ce_max"] = 0.0, payload["ce_alvo"]
        return {chave: payload[chave] for chave in PADRAO_SETPOINTS}
    except (ValueError, KeyError):
        return None


def mensagem_setpoints(setpoints: dict) -> dict:
    """Mensagem de setpoints para a placa. Inclui ce_alvo (o máximo da faixa)
    porque o firmware guarda um único valor de CE; ela não aciona nada."""
    return {"tipo": "setpoints", **setpoints, "ce_alvo": setpoints["ce_max"]}


def modo_configurado(db: Session, device_id: str) -> str | None:
    """Último modo pedido pelo painel. None se nunca foi alterado."""
    ultimo = _ultimo_log(db, device_id, "modo_operacao")
    return ultimo.acao if ultimo is not None else None


def modo_operacao_atual(db: Session, device_id: str) -> str:
    """Modo pedido pelo painel; sem nenhuma troca registrada ainda, o que a
    própria placa reportou e, por último, o padrão do firmware."""
    modo = modo_configurado(db, device_id)
    if modo is not None:
        return modo
    estado = db.get(DeviceEstado, device_id)
    if estado is not None and estado.modo is not None:
        return estado.modo
    return PADRAO_MODO_OPERACAO


def mensagens_de_configuracao(db: Session, device_id: str) -> list[dict]:
    """O que enviar à placa logo após ela conectar (no lugar das antigas
    mensagens retidas do MQTT). Só vai o que o painel de fato configurou: sem nenhum
    registro, a placa mantém a configuração local dela, como acontecia sem
    mensagem retida no broker."""
    mensagens = []
    setpoints = setpoints_configurados(db, device_id)
    if setpoints is not None:
        mensagens.append(mensagem_setpoints(setpoints))
    modo = modo_configurado(db, device_id)
    if modo is not None:
        mensagens.append({"tipo": "modo_operacao", "modo": modo})
    return mensagens
