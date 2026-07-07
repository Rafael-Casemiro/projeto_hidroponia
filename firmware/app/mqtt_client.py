import asyncio
import ujson
from umqtt.robust import MQTTClient
from app import sensors, storage
import device_config

_cliente = None


def _ao_receber_mensagem(topico, mensagem):
    """Despacha o comando recebido para a mesma lógica já usada pelo painel local —
    sem duplicar controle de hardware nem de configuração de cultivo."""
    try:
        comando = ujson.loads(mensagem)
    except ValueError:
        print(f"[MQTT] Payload inválido recebido: {mensagem}")
        return

    tipo = comando.get("tipo")
    if tipo == "rele":
        sensors.acionar_rele(comando.get("rele"), comando.get("acao") == "ligar")
    elif tipo == "setpoints":
        storage.atualizar_setpoints(
            comando.get("ph_min"), comando.get("ph_max"),
            comando.get("ce_alvo"), comando.get("intervalo_bomba"),
        )
    elif tipo == "modo_operacao":
        storage.alterar_modo_operacao(comando.get("modo"))
    else:
        print(f"[MQTT] Tipo de comando desconhecido: {tipo}")


def _conectar():
    global _cliente
    topico_status = f"devices/{device_config.DEVICE_ID}/status".encode()
    cliente = MQTTClient(
        client_id=device_config.DEVICE_ID,
        server=device_config.MQTT_HOST,
        port=device_config.MQTT_PORT,
        user=device_config.DEVICE_ID,
        password=device_config.DEVICE_SECRET,
        keepalive=30,
        ssl=True,
        ssl_params={"server_hostname": device_config.MQTT_HOST},
    )
    cliente.set_last_will(topico_status, b"offline", retain=True)
    cliente.set_callback(_ao_receber_mensagem)
    cliente.connect()
    cliente.publish(topico_status, b"online", retain=True)
    cliente.subscribe(f"devices/{device_config.DEVICE_ID}/comando".encode())
    print("[MQTT] Conectado e inscrito no tópico de comando.")
    _cliente = cliente


async def loop_mqtt():
    """Tarefa dedicada: verifica mensagens MQTT em intervalo curto (quase
    instantâneo) e reconecta com backoff exponencial em caso de falha, sem
    travar o loop principal (o WDT protege contra travamento total)."""
    global _cliente
    atraso_reconexao = 2
    while True:
        try:
            if _cliente is None:
                _conectar()
                atraso_reconexao = 2
            _cliente.check_msg()
            await asyncio.sleep_ms(300)
        except Exception as e:
            print(f"[MQTT] Erro de conexão: {e}. Tentando novamente em {atraso_reconexao}s...")
            _cliente = None
            await asyncio.sleep(atraso_reconexao)
            atraso_reconexao = min(atraso_reconexao * 2, 60)
