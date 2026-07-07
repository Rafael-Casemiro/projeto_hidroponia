import ujson
import urequests

try:
    import device_config
except ImportError:
    device_config = None


def enviar_telemetria(dados):
    """POST best-effort da leitura atual para o backend.

    Falha silenciosamente (log local, tenta de novo no próximo ciclo) — a
    automação local do ESP32 nunca depende do resultado desta chamada.
    """
    if device_config is None:
        return
    try:
        resposta = urequests.post(
            f"{device_config.BACKEND_URL}/api/devices/{device_config.DEVICE_ID}/telemetria",
            headers={
                "Content-Type": "application/json",
                "X-Device-Id": device_config.DEVICE_ID,
                "X-Device-Secret": device_config.DEVICE_SECRET,
            },
            data=ujson.dumps(dados),
            timeout=5,
        )
        resposta.close()
    except Exception as e:
        print(f"[TELEMETRIA] Falha ao enviar (será tentado no próximo ciclo): {e}")
