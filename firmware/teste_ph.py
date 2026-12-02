"""Teste de bancada do sensor de pH: leitura contínua.

Roda da RAM, sem gravar nada na placa:
    mpremote connect COM5 run teste_ph.py     (Linux: u0 no lugar de COM5)

Interrompe o firmware normal enquanto roda. Ctrl+C encerra; depois, reinicie a
placa (botão EN ou `mpremote connect COM5 reset`) para voltar ao firmware.

A cada ~10 s mostra:
- tensao_V: tensão média na saída do módulo (50 amostras), para recalibração;
- ph_formula: PH_M * tensão + PH_B, com essa mesma tensão;
- ph_firmware: o valor que o firmware manda ao painel, calculado pelo próprio
  driver (app/drivers/ph_sensor.py: 20 leituras, descarta 4 maiores e 4 menores).

O relé do TDS fica desligado o tempo todo, como na leitura de pH do firmware:
a sonda de TDS ligada na mesma solução distorce o pH.
"""
import asyncio
import time

from machine import ADC, WDT, Pin

from app.drivers.ph_sensor import PH_B, PH_M, obter_ph_estavel

PINO_PH = 34

# Segurança: relés dos atuadores desligados (acionados em nível baixo)
for pino in (26, 32, 13):  # válvula, pH+, pH-
    Pin(pino, Pin.OUT, value=1)
Pin(25, Pin.OUT, value=0)  # motobomba desligada (acionada em nível ALTO)
Pin(21, Pin.OUT, value=0)  # relé do TDS desligado (acionado em nível ALTO)

# O main.py já ligou o watchdog (40 s), que não pode ser desligado no ESP32.
try:
    wdt = WDT(timeout=40000)
except Exception as e:
    wdt = None
    print("Aviso: watchdog não configurado:", e)

adc_ph = ADC(Pin(PINO_PH))
adc_ph.atten(ADC.ATTN_11DB)
adc_ph.width(ADC.WIDTH_12BIT)


def tensao_media():
    soma = 0
    for _ in range(50):
        soma += adc_ph.read()
        time.sleep_ms(5)
    return soma / 50 / 4095.0 * 3.3


async def principal():
    print("PH_M=%s PH_B=%s" % (PH_M, PH_B))
    print("n;tempo_s;tensao_V;ph_formula;ph_firmware")
    n = 0
    inicio = time.ticks_ms()
    while True:
        if wdt:
            wdt.feed()
        v = tensao_media()
        ph_firmware = await obter_ph_estavel(adc_ph)  # ~9 s
        n += 1
        t = time.ticks_diff(time.ticks_ms(), inicio) / 1000
        print("%d;%.1f;%.4f;%.2f;%.2f" % (n, t, v, PH_M * v + PH_B, ph_firmware))


# Ctrl+C no firmware deixa as tarefas dele na fila do asyncio; sem limpar,
# elas voltariam a rodar junto com o teste (e mexeriam no relé do TDS).
asyncio.new_event_loop()
asyncio.run(principal())
