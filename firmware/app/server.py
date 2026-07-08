from microdot import Microdot, send_file
import os
import time
import asyncio
import gc
import network
from app.sensors import atualizar_leituras_cache, iniciar_wdt, loop_wdt
from app.mqtt_client import loop_mqtt

gc.collect()
from app.routes import registrar_rotas
from app.logger import iniciar_logger

# Instancia o servidor web
app = Microdot()

# ==========================================
# REGISTRAR ROTAS DE API PRIMEIRO (ANTES DA ROTA CORINGA!)
# ==========================================
registrar_rotas(app)

import gc

# ... (manter imports existentes)

# ==========================================
# ROTAS DE ARQUIVOS ESTÁTICOS (Frontend)
# ==========================================

def get_safe_path(filename):
    """Garante que o caminho do arquivo seja absoluto e válido."""
    path = f"/data/statics/{filename}"
    return path

@app.route('/')
def rota_raiz(request):
    gc.collect() # Libera RAM antes de ler arquivos
    try:
        return send_file(get_safe_path('tela_login.html'), max_age=0)
    except Exception as e:
        print(f"[SERVER] Erro ao servir tela_login.html: {e}")
        return f"Erro Interno: Não foi possível carregar a página de login ({e})", 500

@app.route('/<path:nome_arquivo>')
def servir_estaticos(request, nome_arquivo):
    gc.collect() # Libera RAM antes de ler arquivos
    caminho_real = get_safe_path(nome_arquivo)

    content_type = 'text/html'
    if nome_arquivo.endswith('.css'):
        content_type = 'text/css'
    elif nome_arquivo.endswith('.js'):
        content_type = 'application/javascript'

    try:
        return send_file(caminho_real, content_type=content_type, max_age=0)
    except Exception as e:
        print(f"[SERVER] Erro ao servir arquivo {nome_arquivo}: {e}")
        return f"Erro 404: Arquivo {nome_arquivo} não encontrado ou ilegível", 404

# ==========================================
# INICIALIZAÇÃO DA API E DO SERVIDOR
# ==========================================

async def loop_sensores_async():
    """Tarefa assíncrona que atualiza o cache de sensores sem travar o servidor."""
    print("[SENSORS] Iniciando loop de monitoramento assíncrono...")
    while True:
        try:
            await atualizar_leituras_cache()
            await asyncio.sleep(5)
        except Exception as e:
            print(f"[SENSORS] Erro no loop assíncrono: {e}")
            await asyncio.sleep(10)

async def iniciar_servidor():
    """
    Função chamada pelo main.py para dar a partida no servidor web.
    Agora é assíncrona para evitar conflitos de loop de eventos.
    """
    try:
        iniciar_logger()
    except Exception as e:
        print(f"[⚠️ AVISO] Erro ao iniciar logger: {e}")

    # 40s (não 20s): em teste real, uma tentativa de handshake MQTT+TLS com
    # falha de alocação de memória (heap fragmentado) pode travar dentro do
    # próprio umqtt/mbedTLS por mais de 20s sem lançar exceção — o socket
    # interno não tem timeout configurável. 20s ainda causou abort do task
    # watchdog do ESP-IDF nesse cenário.
    iniciar_wdt(timeout_ms=40000)

    wlan = network.WLAN(network.STA_IF)
    ip = wlan.ifconfig()[0] if wlan.isconnected() else '0.0.0.0'

    print("=========================================")
    print("HydroPrecision OS - Servidor Web Iniciando")
    print(f"URL de acesso: http://{ip}:8080")
    print("=========================================")

    asyncio.create_task(loop_wdt())
    asyncio.create_task(loop_sensores_async())
    asyncio.create_task(loop_mqtt())
    print("\n[SENSORS] Monitoramento assíncrono reativado.")

    # Inicia o servidor de forma assíncrona
    print(f"\n>>> Servidor rodando em http://{ip}:8080 <<<\n")
    try:
        await app.start_server(host='0.0.0.0', port=8080, debug=False)
    except OSError as e:
        if e.args[0] == -203:
            print("\n[ERRO] Porta 8080 já está em uso (OSError -203)!")
            print("Causas comuns: Soft-reboot sem fechar o servidor anterior.")
            print("Sugerido: Reinicialização total (Hard Reset) da placa.")
            raise e
        else:
            raise e
