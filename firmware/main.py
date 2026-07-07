# Arquivo: src/main.py
import asyncio
from app.server import iniciar_servidor
import time

# Pequeno delay de segurança antes de iniciar o servidor
time.sleep(1)

print("Inicializando o HydroPrecision OS...")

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
