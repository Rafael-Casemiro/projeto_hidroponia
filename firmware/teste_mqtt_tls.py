"""
Script de validação manual — RODAR ISOLADO no REPL do ESP32 antes de integrar
o cliente MQTT ao restante do firmware (server.py). Valida que a placa
consegue abrir uma conexão MQTT+TLS sem estourar RAM nem travar.

Uso: copiar para a placa (ex: `mpremote connect <porta> cp teste_mqtt_tls.py :`)
e rodar via `mpremote connect <porta> run teste_mqtt_tls.py`, com Wi-Fi já
conectado (ver boot.py).
"""
import gc
import time
from umqtt.simple import MQTTClient
import device_config

print(f"[TESTE] RAM livre antes de conectar: {gc.mem_free()} bytes")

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

topico_comando = f"devices/{device_config.DEVICE_ID}/comando".encode()


def ao_receber(topico, mensagem):
    print(f"[TESTE] Mensagem recebida em {topico}: {mensagem}")


cliente.set_callback(ao_receber)
cliente.connect()
print(f"[TESTE] Conectado! RAM livre após conectar: {gc.mem_free()} bytes")

cliente.subscribe(topico_comando)
print(f"[TESTE] Inscrito em {topico_comando}. Aguardando mensagens por 30s...")
print("[TESTE] Publique manualmente no tópico acima (ex: via MQTT Explorer ou "
      "`mosquitto_pub -h <host> -p 8883 --cafile <ca.pem> -u <device_id> -P <device_secret> "
      "-t devices/<device_id>/comando -m '{\"tipo\":\"rele\",\"rele\":\"motobomba\",\"acao\":\"ligar\"}'`) "
      "e confirme que a mensagem aparece no console.")

inicio = time.time()
while time.time() - inicio < 30:
    cliente.check_msg()
    time.sleep_ms(300)

cliente.disconnect()
print("[TESTE] Desconectado. Validação concluída.")
