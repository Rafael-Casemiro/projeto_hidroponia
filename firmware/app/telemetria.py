from app import nuvem


def enviar_telemetria(dados):
    """Agenda a leitura atual para envio ao backend (best-effort).

    Não faz I/O de rede: a automação do ESP32 nunca espera nem depende do
    resultado desta chamada. Ver nuvem.publicar_telemetria.
    """
    nuvem.publicar_telemetria(dados)


def enviar_estado(dados):
    """Agenda o estado atual (modo + relés) para envio ao backend.
    Mesmas garantias de enviar_telemetria: sem I/O, só o mais recente."""
    nuvem.publicar_estado(dados)
