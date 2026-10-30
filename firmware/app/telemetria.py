from app import mqtt_client


def enviar_telemetria(dados):
    """Agenda a leitura atual para publicação via MQTT (best-effort).

    Não faz I/O de rede: a automação do ESP32 nunca espera nem depende do
    resultado desta chamada. Ver mqtt_client.publicar_telemetria.
    """
    mqtt_client.publicar_telemetria(dados)
