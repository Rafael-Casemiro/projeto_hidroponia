"""Teste de bancada do DS18B20: leitura contínua de temperatura.

Roda da RAM, sem gravar nada na placa:
    mpremote connect COM5 run teste_temperatura.py     (Linux: u0 no lugar de COM5)

Interrompe o firmware normal enquanto roda. Ctrl+C encerra; depois, reinicie a
placa (botão EN ou `mpremote connect COM5 reset`) para voltar ao firmware.

Mostra o valor bruto do sensor e o corrigido com o mesmo OFFSET_TEMP do
firmware (app/drivers/tds_sensor.py), que é o que aparece no painel.
"""
import time

import ds18x20
import onewire
from machine import WDT, Pin

PINO_DS18B20 = 4
OFFSET_TEMP = 1.9      # igual a app/drivers/tds_sensor.py
INTERVALO_MS = 2000

# Segurança: relés dos atuadores desligados (acionados em nível baixo)
for pino in (26, 32, 13):  # válvula, pH+, pH-
    Pin(pino, Pin.OUT, value=1)
Pin(25, Pin.OUT, value=0)  # motobomba desligada (acionada em nível ALTO)
Pin(21, Pin.OUT, value=0)  # relé do TDS desligado (acionado em nível ALTO)

# O main.py já ligou o watchdog (40 s) e ele não pode ser desligado no ESP32;
# sem alimentá-lo, a placa reiniciaria no meio do teste.
try:
    wdt = WDT(timeout=40000)
except Exception as e:
    wdt = None
    print("Aviso: watchdog não configurado:", e)

sensor = ds18x20.DS18X20(onewire.OneWire(Pin(PINO_DS18B20)))
roms = sensor.scan()
if not roms:
    raise SystemExit("DS18B20 não encontrado no GPIO %d. Confira dados, VCC, GND e o resistor de 4,7 kΩ." % PINO_DS18B20)
print("DS18B20 encontrado:", ["".join("%02x" % b for b in r) for r in roms])
print("n;tempo_s;bruto_C;painel_C")

n = 0
inicio = time.ticks_ms()
while True:
    if wdt:
        wdt.feed()
    try:
        sensor.convert_temp()
        time.sleep_ms(750)  # conversão em 12 bits
        bruto = sensor.read_temp(roms[0])
        n += 1
        t = time.ticks_diff(time.ticks_ms(), inicio) / 1000
        # 85.0 = valor de power-on (leitura antes de converter); -127 = falha de comunicação
        aviso = "  <- leitura inválida" if bruto in (85.0, -127.0) else ""
        print("%d;%.1f;%.2f;%.2f%s" % (n, t, bruto, bruto + OFFSET_TEMP, aviso))
    except Exception as e:
        print("Erro de leitura:", e)
    time.sleep_ms(INTERVALO_MS - 750)
