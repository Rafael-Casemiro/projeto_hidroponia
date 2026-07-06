# Script isolado para TESTAR e CALIBRAR o sensor analógico de pH
# comparando com um sensor de pH digital de referência.
#
# NÃO faz parte do main.py — roda sozinho, sem Wi-Fi, sem servidor, sem relés.
#
# Como usar (via Thonny ou mpremote):
#   1) Se o main.py estiver rodando, dê Ctrl+C no REPL para pará-lo.
#   2) Envie este arquivo para o ESP32 (Thonny: "Salvar como" no dispositivo,
#      ou mpremote: mpremote cp teste_ph_calibracao.py :).
#   3) No REPL, rode:
#        import teste_ph_calibracao as t
#        t.monitorar()      -> mostra tensão/pH em tempo real (comparar com o digital)
#        t.calibrar()       -> fluxo guiado para gerar novos PH_M / PH_B
#
# Wiring: mesmo pino usado em produção (GPIO34, ADC1_CH6), sem alterar o hardware.

from machine import Pin, ADC
import time

PINO_PH = 34  # mesmo pino do main.py (PINO_PH)

# === Calibração atual (copiada de app/drivers/ph_sensor.py) ===
PH_M = -6.5333944
PH_B = 18.841526

adc_ph = ADC(Pin(PINO_PH))
adc_ph.atten(ADC.ATTN_11DB)
adc_ph.width(ADC.WIDTH_12BIT)


def ler_tensao_media(amostras=50, atraso_ms=5):
    """Média de N leituras do ADC, igual à lógica usada em produção."""
    soma = 0
    for _ in range(amostras):
        soma += adc_ph.read()
        time.sleep_ms(atraso_ms)
    media_raw = soma / amostras
    tensao = (media_raw / 4095.0) * 3.3
    return tensao, media_raw


def ph_atual(tensao):
    ph = (PH_M * tensao) + PH_B
    if ph < 0:
        ph = 0
    elif ph > 14:
        ph = 14
    return ph


def monitorar(intervalo_s=1):
    """
    Imprime tensão/pH continuamente. Deixe a sonda analógica e o sensor
    digital juntos na mesma solução e compare os valores em tempo real.
    Ctrl+C para parar.
    """
    print("Monitorando sensor de pH (Ctrl+C para parar)...\n")
    try:
        while True:
            tensao, raw = ler_tensao_media()
            print("RAW={:.0f}  Tensao={:.4f} V  pH (calibracao atual)={:.2f}".format(
                raw, tensao, ph_atual(tensao)
            ))
            time.sleep(intervalo_s)
    except KeyboardInterrupt:
        print("Monitoramento interrompido.")


def regressao_linear(pontos):
    """Ajusta pH = M*V + B pelos mínimos quadrados a partir de (tensao, ph_ref)."""
    n = len(pontos)
    soma_x = sum(p[0] for p in pontos)
    soma_y = sum(p[1] for p in pontos)
    soma_xy = sum(p[0] * p[1] for p in pontos)
    soma_x2 = sum(p[0] ** 2 for p in pontos)

    denom = (n * soma_x2 - soma_x ** 2)
    if denom == 0:
        raise ValueError("Tensões idênticas em todos os pontos — não dá para calcular a reta.")

    m = (n * soma_xy - soma_x * soma_y) / denom
    b = (soma_y - m * soma_x) / n
    return m, b


def calibrar():
    """
    Fluxo guiado de calibração multi-ponto:
      1) Mergulhe a sonda analógica E o sensor digital na MESMA solução.
      2) Espere o valor do sensor digital estabilizar.
      3) Digite o pH lido no sensor digital e pressione Enter — o script
         mede a tensão da sonda analógica nesse instante.
      4) Repita para pelo menos 2 soluções diferentes (ideal: pH 4, 7 e 10).
      5) Digite 'f' para finalizar e calcular PH_M / PH_B.
    """
    pontos = []
    print("=== CALIBRAÇÃO DO SENSOR DE PH ===")
    print("Mergulhe a sonda analógica e o sensor digital na mesma solução.")
    print("Digite 'f' quando terminar de coletar os pontos.\n")

    while True:
        entrada = input("pH de referencia (sensor digital) [ou 'f' para finalizar]: ").strip()
        if entrada.lower() == "f":
            break
        try:
            ph_ref = float(entrada.replace(",", "."))
        except ValueError:
            print("Valor invalido, tente novamente.")
            continue

        print("Lendo tensao (aguarde a media estabilizar)...")
        tensao, raw = ler_tensao_media(amostras=100, atraso_ms=10)
        print("-> Tensao medida: {:.4f} V (RAW={:.0f}) para pH {}\n".format(tensao, raw, ph_ref))
        pontos.append((tensao, ph_ref))

    if len(pontos) < 2:
        print("Sao necessarios pelo menos 2 pontos para calibrar.")
        return

    m, b = regressao_linear(pontos)

    print("\n=== RESULTADO DA CALIBRACAO ===")
    for tensao, ph_ref in pontos:
        ph_calc = m * tensao + b
        print("V={:.4f} V | pH referencia={} | pH calculado={:.2f}".format(tensao, ph_ref, ph_calc))

    print("\nPH_M = {:.7f}".format(m))
    print("PH_B = {:.6f}".format(b))
    print("\nCopie esses dois valores para app/drivers/ph_sensor.py (PH_M e PH_B).")


print("Modulo de teste do sensor de pH carregado.")
print("Use t.monitorar() para comparar em tempo real, ou t.calibrar() para gerar novos PH_M/PH_B.\n")
