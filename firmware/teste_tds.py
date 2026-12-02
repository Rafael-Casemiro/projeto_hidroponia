"""Teste de bancada do sensor de TDS: leitura contínua.

Roda da RAM, sem gravar nada na placa:
    mpremote connect COM5 run teste_tds.py     (Linux: u0 no lugar de COM5)

Interrompe o firmware normal enquanto roda. Ctrl+C encerra; depois, reinicie a
placa (botão EN ou `mpremote connect COM5 reset`) para voltar ao firmware.

Liga o relé do TDS (alimentação do sensor), espera 10 s como o firmware e,
a cada ~6 s, mostra:
- tensao_V: tensão média na saída do módulo (mesma rotina do driver);
- temp_C: temperatura do DS18B20 já com OFFSET_TEMP (usada na compensação);
- ce_mS_cm e tds_ppm: o que o firmware manda ao painel, calculado pelo próprio
  driver (app/drivers/tds_sensor.py: compensação de temperatura, calibração
  por faixas e mediana de 15 leituras). CE = TDS / 500.
"""
import asyncio
import time

from machine import ADC, WDT, Pin

from app.drivers.tds_sensor import init_hardware, ler_tensao_tds, medir_tds_estavel

PINO_ADC_TDS = 35
PINO_RELE_TDS = 21
RELE_TDS_LIGADO = 1     # relé do TDS acionado em nível alto (igual a app/sensors.py)
RELE_TDS_DESLIGADO = 0

# Segurança: relés dos atuadores desligados (acionados em nível baixo)
for pino in (26, 32, 13):  # válvula, pH+, pH-
    Pin(pino, Pin.OUT, value=1)
Pin(25, Pin.OUT, value=0)  # motobomba desligada (acionada em nível ALTO)

# O main.py já ligou o watchdog (40 s), que não pode ser desligado no ESP32.
try:
    wdt = WDT(timeout=40000)
except Exception as e:
    wdt = None
    print("Aviso: watchdog não configurado:", e)

adc_tds = ADC(Pin(PINO_ADC_TDS))
adc_tds.atten(ADC.ATTN_11DB)
adc_tds.width(ADC.WIDTH_12BIT)
rele_tds = Pin(PINO_RELE_TDS, Pin.OUT, value=RELE_TDS_DESLIGADO)
ds_sensor, roms = init_hardware()


async def principal():
    rele_tds.value(RELE_TDS_LIGADO)  # sensor de TDS alimentado
    print("Relé do TDS ligado. Aguardando 10 s de estabilização...")
    for _ in range(10):
        if wdt:
            wdt.feed()
        await asyncio.sleep(1)

    print("n;tempo_s;tensao_V;temp_C;ce_mS_cm;tds_ppm")
    n = 0
    inicio = time.ticks_ms()
    while True:
        if wdt:
            wdt.feed()
        v = await ler_tensao_tds(adc_tds)
        temp, ce, tds = await medir_tds_estavel(adc_tds, ds_sensor, roms)
        n += 1
        t = time.ticks_diff(time.ticks_ms(), inicio) / 1000
        if ce is None:
            print("%d;%.1f;%.4f;%.2f;erro;erro" % (n, t, v, temp))
        else:
            print("%d;%.1f;%.4f;%.2f;%.3f;%.1f" % (n, t, v, temp, ce, tds))


# Ctrl+C no firmware deixa as tarefas dele na fila do asyncio; sem limpar,
# elas voltariam a rodar junto com o teste (e mexeriam no relé do TDS).
asyncio.new_event_loop()
try:
    asyncio.run(principal())
finally:
    rele_tds.value(RELE_TDS_DESLIGADO)  # desliga o sensor ao sair
