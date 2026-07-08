from app import mqtt_client


def enviar_telemetria(dados):
    """Publica a leitura atual via MQTT (best-effort).

    Não fatal ao cache local — a automação do ESP32 nunca depende do
    resultado desta chamada. Ver mqtt_client.publicar_telemetria para o
    motivo de usar MQTT em vez de HTTPS.
    """
    mqtt_client.publicar_telemetria(dados)
