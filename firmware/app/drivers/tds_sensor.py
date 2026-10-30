import machine
import onewire
import ds18x20
import asyncio
import time

# ==========================================
# CONFIGURAÇÕES DE CALIBRAÇÃO
# ==========================================
OFFSET_TEMP = 1.9

def init_hardware():
    """Inicializa o sensor de temperatura DS18B20."""
    try:
        ds_pin = machine.Pin(4)
        ds_sensor = ds18x20.DS18X20(onewire.OneWire(ds_pin))
        roms = ds_sensor.scan()
        print(f"[DRIVER TDS] Sensor de temperatura DS18B20 encontrado: {roms}")
        return ds_sensor, roms
    except Exception as e:
        print(f"[DRIVER TDS] Erro na inicialização do hardware (DS18B20): {e}")
        return None, None

async def ler_tensao_tds(adc_obj):
    """
    Realiza leitura assíncrona do ADC interno do ESP32 para o TDS.
    Lê 40 vezes, descarta os extremos e faz a média.

    Ordena e soma as leituras brutas (inteiros pequenos, sem alocação no
    heap) e converte para tensão uma vez só: como a conversão é linear e
    crescente, descartar os extremos antes ou depois dá o mesmo resultado,
    sem criar um float por amostra nem a cópia do fatiamento.
    """
    amostras = []

    for _ in range(40):
        amostras.append(adc_obj.read())
        await asyncio.sleep_ms(5)

    amostras.sort()
    soma_bruta = 0
    for i in range(8, 32):  # Descarta os 8 menores e 8 maiores (filtro de ruído)
        soma_bruta += amostras[i]

    return (soma_bruta / 24 / 4095.0) * 3.3

def calcular_tds_base(tensao, temp):
    comp = 1 + 0.02 * (temp - 25)
    tensao_comp = tensao / comp

    return (133.42 * tensao_comp**3 -
            255.86 * tensao_comp**2 +
            857.39 * tensao_comp)

def corrigir_tds(tds_base):
    # pontos de calibração
    x1, k1 = 337.83, 0.7874
    x2, k2 = 640.63, 0.7508
    x3, k3 = 1448.13, 0.5773

    if tds_base <= x1:
        k = k1
    elif tds_base <= x2:
        k = k1 + (k2 - k1) * ((tds_base - x1) / (x2 - x1))
    elif tds_base <= x3:
        k = k2 + (k3 - k2) * ((tds_base - x2) / (x3 - x2))
    else:
        k = k3

    return tds_base * k
async def medir_tds_estavel(adc_obj, ds_sensor, roms):
    """
    Realiza o ciclo de leituras para Temp, EC e TDS de forma assíncrona.
    """
    leituras_ec = []
    leituras_tds = []
    temp_final = 25.0

    if not adc_obj:
        print("⚠️ ADC do TDS não está configurado!")
        return temp_final, None, None

    try:
        # 1. Lê a temperatura via OneWire SÍNCRONO (OneWire exige timing perfeito)
        if roms and ds_sensor:
            try:
                ds_sensor.convert_temp()
                await asyncio.sleep_ms(750) # Espera sem travar o event loop
                temp_final = ds_sensor.read_temp(roms[0]) + OFFSET_TEMP
            except Exception as e:
                print(f"Erro ao ler temperatura: {e}")

        # 2. Faz leituras do ADC do ESP32 (TDS)
        # 20 iterações, ignorando as 5 primeiras para estabilização
        for i in range(20):
            if i < 5:
                await asyncio.sleep(0.5)
                continue

            v = await ler_tensao_tds(adc_obj)

            if v < 0.05:
                continue

            tds_base = calcular_tds_base(v, temp_final)
            tds = corrigir_tds(tds_base)
            ec = tds / 500  # padrão NaCl
            
            leituras_ec.append(ec)
            leituras_tds.append(tds)
            
    except Exception as e:
        print(f"[DRIVER TDS] Erro crítico no ciclo de leitura ADC: {e}")
        return temp_final, None, None

    if not leituras_ec:
        return temp_final, 0.0, 0.0

    # Filtro de Mediana
    leituras_ec.sort()
    leituras_tds.sort()
    
    ec_final = leituras_ec[len(leituras_ec)//2]
    tds_final = leituras_tds[len(leituras_tds)//2]

    return temp_final, ec_final, tds_final