import json
import ssl

import paho.mqtt.client as mqtt

from app.config import get_settings

settings = get_settings()


def publicar_comando(device_id: str, payload: dict) -> None:
    """Abre uma conexão MQTT pontual, publica o comando e desconecta.

    `payload` sempre traz a chave "tipo" ("rele" | "setpoints" | "modo_operacao")
    para o ESP32 despachar para o handler correto sem duplicar lógica de
    controle (ver plano de firmware).

    Usa credenciais de serviço do backend (settings.mqtt_username/password),
    distintas do device_id/device_secret do ESP32: o backend precisa publicar
    em devices/{device_id}/comando para qualquer dispositivo, não só o seu.
    """
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=10)
    client.loop_start()
    try:
        topico = f"devices/{device_id}/comando"
        info = client.publish(topico, json.dumps(payload), qos=1)
        info.wait_for_publish(timeout=5)
    finally:
        client.loop_stop()
        client.disconnect()
