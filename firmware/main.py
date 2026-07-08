# Arquivo: src/main.py
import asyncio
import time

# Pequeno delay de segurança antes de iniciar o servidor
time.sleep(1)

print("Inicializando o HydroPrecision OS...")

# Conecta ao MQTT ANTES de importar app.server: essa import instancia o
# Microdot e registra as rotas, o que fragmenta o heap e impede o handshake
# TLS/RSA de encontrar um bloco de RAM contíguo grande o bastante depois.
from app.mqtt_client import conectar_inicial
conectar_inicial()

from app.server import iniciar_servidor

async def main():
    # A gestão do loop de sensores e servidor agora corre no mesmo loop assíncrono
    await iniciar_servidor()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\nDesligando HydroPrecision OS...")
except Exception as e:
    import sys
    print("\n[FALHA CRÍTICA] Erro não tratado no event loop:")
    sys.print_exception(e)
    print("\nO sistema irá reiniciar em 5 segundos para tentar recuperar...")
    time.sleep(5)
    import machine
    machine.reset()
