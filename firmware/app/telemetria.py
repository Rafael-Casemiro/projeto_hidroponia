from app import mqtt_client


def enviar_telemetria(dados):
    """Agenda a leitura atual para publicação via MQTT (best-effort).

    Não faz I/O de rede: a automação do ESP32 nunca espera nem depende do
    resultado desta chamada. Ver mqtt_client.publicar_telemetria.
    """
    mqtt_client.publicar_telemetria(dados)


def enviar_estado(dados):
    """Agenda o estado atual (modo + relés) para publicação retida via MQTT.
    Mesmas garantias de enviar_telemetria: sem I/O, só o mais recente."""
    mqtt_client.publicar_estado(dados)
