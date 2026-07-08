import asyncio
import gc
import time
import ujson
from umqtt.simple import MQTTClient
from app import sensors, storage

try:
    import device_config
except ImportError:
    device_config = None

_cliente = None
_ultimo_ping = 0


def _ao_receber_mensagem(topico, mensagem):
    """Despacha o comando recebido para a mesma lógica já usada pelo painel local —
    sem duplicar controle de hardware nem de configuração de cultivo."""
    try:
        comando = ujson.loads(mensagem)
    except ValueError:
        print(f"[MQTT] Payload inválido recebido: {mensagem}")
        return

    try:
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
    except Exception as e:
        # Erro no processamento do comando não deve derrubar a conexão MQTT,
        # que continua saudável — só o payload/comando era inválido.
        print(f"[MQTT] Erro ao processar comando: {e}")
        return


def _conectar():
    global _cliente, _ultimo_ping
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
    try:
        cliente.connect()
    except Exception:
        # Se o handshake falhar no meio do caminho, o socket/contexto TLS
        # parcialmente criado precisa ser fechado explicitamente — sem isso,
        # cada tentativa falha vaza memória (visto em teste real: RAM livre
        # caindo a cada nova tentativa), até a próxima tentativa não ter
        # memória contígua suficiente para o handshake RSA.
        try:
            cliente.disconnect()
        except Exception:
            pass
        raise
    cliente.publish(topico_status, b"online", retain=True)
    cliente.subscribe(f"devices/{device_config.DEVICE_ID}/comando".encode())
    print("[MQTT] Conectado e inscrito no tópico de comando.")
    _cliente = cliente
    _ultimo_ping = time.time()


async def loop_mqtt():
    """Tarefa dedicada: verifica mensagens MQTT em intervalo curto (quase
    instantâneo) e reconecta com backoff exponencial em caso de falha, sem
    travar o loop principal (o WDT protege contra travamento total)."""
    global _cliente, _ultimo_ping
    if device_config is None:
        print("[MQTT] device_config não encontrado — recursos de nuvem desativados.")
        return
    atraso_reconexao = 2
    intervalo_ping = 15  # segundos — bem menor que o keepalive de 30s
    while True:
        try:
            if _cliente is None:
                # Alimenta o WDT logo antes do connect()/handshake TLS, que é
                # bloqueante e não cede o loop assíncrono — dá o máximo de
                # margem possível para essa operação específica. Também força
                # uma coleta de lixo antes: o handshake TLS (RSA) precisa de
                # um bloco contíguo razoável de RAM livre, e o resto do
                # firmware (servidor web, sensores) já está todo carregado
                # nesse ponto, diferente do teste isolado.
                sensors.alimentar_wdt()
                gc.collect()
                print(f"[MQTT] RAM livre antes de conectar: {gc.mem_free()} bytes")
                _conectar()
                atraso_reconexao = 2
            _cliente.check_msg()
            if time.time() - _ultimo_ping >= intervalo_ping:
                _cliente.ping()
                _ultimo_ping = time.time()
            await asyncio.sleep_ms(300)
        except Exception as e:
            print(f"[MQTT] Erro de conexão: {e}. Tentando novamente em {atraso_reconexao}s...")
            _cliente = None
            await asyncio.sleep(atraso_reconexao)
            atraso_reconexao = min(atraso_reconexao * 2, 60)
