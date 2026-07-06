import time
import os
import network

try:
    from secrets import WIFI_SSID, WIFI_PASS
except Exception:
    WIFI_SSID = 'REPLACE_WITH_YOUR_SSID'
    WIFI_PASS = 'REPLACE_WITH_YOUR_PASSWORD'

def conectar_wifi(ssid, senha, timeout=15):
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    
    # Reduz a potência do Wi-Fi para evitar "Brown-out" (queda de tensão na placa)
    try:
        wlan.config(txpower=8.5)
    except:
        pass

    if not wlan.isconnected():
        print(f'\nConectando a {ssid}...')
        wlan.connect(ssid, senha)

        start_time = time.time()
        while not wlan.isconnected():
            if time.time() - start_time > timeout:
                print('\n[ERRO] Timeout ao conectar ao Wi-Fi')
                return
            time.sleep(0.5)

    print("\n" + "="*45)
    print(">>> CONECTADO AO WI-FI COM SUCESSO! <<<")
    print(f"Endereço IP: {wlan.ifconfig()[0]}")
    print(f"Caminho de acesso: http://{wlan.ifconfig()[0]}:8080")
    print("="*45 + "\n")


# Cria diretórios básicos em /data se não existirem
for p in ('/data', '/data/statics'):
    try:
        os.mkdir(p)
    except OSError:
        pass


conectar_wifi(WIFI_SSID, WIFI_PASS)

# boot.py finaliza aqui.
# O MicroPython automaticamente executará o arquivo main.py em seguida.
print("⏳ Inicialização do boot concluída. Passando o controle para main.py...")
