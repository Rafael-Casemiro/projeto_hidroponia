import asyncio
import network
from app.sensors import atualizar_leituras_cache, iniciar_wdt, loop_wdt
from app.mqtt_client import loop_mqtt


async def loop_sensores_async():
    """Tarefa assíncrona que atualiza o cache de sensores continuamente."""
    print("[SENSORS] Iniciando loop de monitoramento assíncrono...")
    while True:
        try:
            await atualizar_leituras_cache()
            await asyncio.sleep(5)
        except Exception as e:
            print(f"[SENSORS] Erro no loop assíncrono: {e}")
            await asyncio.sleep(10)


async def iniciar_sistema():
    """Função chamada pelo main.py para dar a partida na automação e na nuvem.

    Não há mais painel web local: monitoramento e controle remoto acontecem
    só pelo frontend na nuvem (a automação de sensores/relés continua
    rodando aqui, independente da nuvem, cumprindo o requisito de
    resiliência da spec sem precisar de um servidor web local).
    """
    iniciar_wdt(timeout_ms=40000)

    wlan = network.WLAN(network.STA_IF)
    ip = wlan.ifconfig()[0] if wlan.isconnected() else '0.0.0.0'

    print("=========================================")
    print("HydroPrecision OS iniciado (sem painel local)")
    print(f"IP: {ip}")
    print("=========================================")

    asyncio.create_task(loop_wdt())
    asyncio.create_task(loop_mqtt())
    await loop_sensores_async()
