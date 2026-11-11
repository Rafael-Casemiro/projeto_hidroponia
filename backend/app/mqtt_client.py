import json
import ssl

import paho.mqtt.client as mqtt

from app.config import get_settings
from app.processamento import processar_estado, processar_status, processar_telemetria

settings = get_settings()

_assinante_telemetria: mqtt.Client | None = None


def _publicar(device_id: str, subtopico: str, payload: dict, retain: bool = False) -> None:
    """Abre uma conexão MQTT pontual, publica e desconecta.

    Usa credenciais de serviço do backend (settings.mqtt_username/password),
    distintas do device_id/device_secret do ESP32: o backend precisa publicar
    em devices/{device_id}/{subtopico} para qualquer dispositivo, não só o seu.
    """
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=10)
    client.loop_start()
    try:
        topico = f"devices/{device_id}/{subtopico}"
        info = client.publish(topico, json.dumps(payload), qos=1, retain=retain)
        info.wait_for_publish(timeout=5)
    finally:
        client.loop_stop()
        client.disconnect()


def publicar_comando(device_id: str, payload: dict) -> None:
    """Publica em devices/{device_id}/comando (não retido — ação momentânea,
    ex: acionar um relé; não deve ser reenviada quando o ESP32 reconectar).

    `payload` sempre traz a chave "tipo" ("rele") para o ESP32 despachar
    para o handler correto sem duplicar lógica de controle (ver plano de
    firmware)."""
    _publicar(device_id, "comando", payload, retain=False)


def publicar_configuracao_setpoints(device_id: str, payload: dict) -> None:
    """Publica retido em devices/{device_id}/config/setpoints.

    Retido (não "comando" momentâneo): permite que o ESP32 sincronize os
    setpoints atuais assim que conecta/reconecta, mesmo que tenha perdido a
    publicação original enquanto estava offline — o broker reentrega a
    última mensagem retida a qualquer novo assinante do tópico."""
    _publicar(device_id, "config/setpoints", payload, retain=True)


def publicar_configuracao_modo(device_id: str, payload: dict) -> None:
    """Publica retido em devices/{device_id}/config/modo_operacao (ver
    publicar_configuracao_setpoints — mesmo raciocínio)."""
    _publicar(device_id, "config/modo_operacao", payload, retain=True)


def _com_sessao(funcao, device_id: str, payload: bytes) -> None:
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        funcao(db, device_id, payload)
    finally:
        db.close()


def _ao_receber_mensagem(client, userdata, message) -> None:
    partes = message.topic.split("/")
    if len(partes) != 3 or partes[0] != "devices":
        return
    device_id, subtopico = partes[1], partes[2]
    try:
        # Confiamos no device_id extraído do tópico (o canal WebSocket, ao
        # contrário, autentica cada placa pelo device_secret).
        if subtopico == "telemetria":
            _com_sessao(processar_telemetria, device_id, message.payload)
        elif subtopico == "estado":
            _com_sessao(processar_estado, device_id, message.payload)
        elif subtopico == "status":
            _com_sessao(processar_status, device_id, message.payload)
    except Exception as e:
        # Uma mensagem com problema (ex: banco fora do ar) não pode matar a
        # thread do paho, senão o assinante para de receber tudo.
        print(f"[MQTT] Erro ao processar {message.topic}: {e}")


def _ao_conectar(client, userdata, flags, reason_code, properties=None) -> None:
    client.subscribe([
        ("devices/+/telemetria", 1),
        ("devices/+/estado", 1),
        ("devices/+/status", 1),
    ])
    print("[MQTT] Assinante conectado e inscrito em devices/+/{telemetria,estado,status}.")


def iniciar_assinante_telemetria() -> None:
    """Mantém uma conexão MQTT persistente assinando devices/+/telemetria.

    Chamada uma vez no startup do FastAPI. Usa connect_async (não connect):
    a conexão real e as tentativas de reconexão acontecem na thread do paho
    (loop_start), então um broker fora do ar no momento do startup não trava
    nem derruba a aplicação — só atrasa a chegada de telemetria.
    """
    global _assinante_telemetria
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.on_connect = _ao_conectar
    client.on_message = _ao_receber_mensagem
    try:
        client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        client.loop_start()
    except Exception as e:
        print(f"[MQTT] Falha ao iniciar assinante de telemetria: {e}")
        return
    _assinante_telemetria = client


def parar_assinante_telemetria() -> None:
    global _assinante_telemetria
    if _assinante_telemetria is not None:
        try:
            _assinante_telemetria.loop_stop()
            _assinante_telemetria.disconnect()
        except Exception:
            pass
        _assinante_telemetria = None
