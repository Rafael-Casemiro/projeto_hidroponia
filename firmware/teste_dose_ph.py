"""Teste de bancada: volume de cada dose das bombas dosadoras de pH.

Liga a bomba escolhida por DURACAO_S (a mesma duração da dose automática,
DURACAO_DOSE_PH_SEGUNDOS em app/sensors.py) REPETICOES vezes, com uma pausa
entre as doses para ler o volume no copo graduado (ou o peso na balança).

Roda na RAM, com o firmware interrompido (Ctrl+C). Ajuste BOMBA antes de rodar:
  "ph_down" -> GPIO 13 (pH-)     "ph_up" -> GPIO 32 (pH+)
"""
import time

from machine import WDT, Pin

BOMBA = "ph_up"
DURACAO_S = 2
REPETICOES = 3
PAUSA_S = 30

PINOS = {"ph_down": 13, "ph_up": 32}
RELE_LIGADO = 0      # relés dos atuadores: acionados em nível BAIXO
RELE_DESLIGADO = 1

# Todos os atuadores desligados antes de começar.
for pino in (26, 32, 13):
    Pin(pino, Pin.OUT, value=RELE_DESLIGADO)
Pin(25, Pin.OUT, value=0)  # motobomba desligada (acionada em nível ALTO)
Pin(21, Pin.OUT, value=0)  # relé do TDS desligado (acionado em nível ALTO)

# O main.py já iniciou o watchdog de 40 s; sem alimentar, a placa reinicia.
wdt = WDT(timeout=40000)

bomba = Pin(PINOS[BOMBA], Pin.OUT, value=RELE_DESLIGADO)
print("TESTE DE DOSE: bomba %s (GPIO %d), %d x %d s, pausa de %d s"
      % (BOMBA, PINOS[BOMBA], REPETICOES, DURACAO_S, PAUSA_S))
print("n;duracao_ms")
try:
    for n in range(1, REPETICOES + 1):
        wdt.feed()
        inicio = time.ticks_ms()
        bomba.value(RELE_LIGADO)
        while time.ticks_diff(time.ticks_ms(), inicio) < DURACAO_S * 1000:
            pass
        bomba.value(RELE_DESLIGADO)
        print("%d;%d" % (n, time.ticks_diff(time.ticks_ms(), inicio)))
        if n < REPETICOES:
            print("Anote o volume da dose %d. Próxima dose em %d s..." % (n, PAUSA_S))
            for restante in range(PAUSA_S, 0, -1):
                wdt.feed()
                if restante in (20, 10, 5, 3, 2, 1):
                    print("  %d s" % restante)
                time.sleep(1)
    print("FIM: anote o volume da última dose.")
finally:
    bomba.value(RELE_DESLIGADO)
    wdt.feed()
