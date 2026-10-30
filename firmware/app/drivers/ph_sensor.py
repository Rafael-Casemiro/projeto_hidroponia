# Driver para Sensor de pH
import asyncio

# === DADOS DE CALIBRAÇÃO (Conforme Snippet do Usuário) ===
PH_M = -6.5333944
PH_B = 18.841526

async def ler_ph_simples(adc_ph):
    """Faz uma leitura de 50 amostras do ADC e retorna 1 valor de pH.

    Soma as leituras brutas (inteiros pequenos, sem alocação no heap) e
    converte para tensão uma vez só — mesma média de antes, sem criar um
    float novo por amostra."""
    soma_bruta = 0
    for _ in range(50):
        soma_bruta += adc_ph.read()
        await asyncio.sleep_ms(5)

    v_media = (soma_bruta / 50 / 4095.0) * 3.3
    ph = (PH_M * v_media) + PH_B
    
    if ph < 0:
        ph = 0
    elif ph > 14:
        ph = 14
        
    return ph

async def obter_ph_estavel(adc_ph, amostras=20):
    """
    Realiza 20 leituras de pH, ignora as 4 maiores e 4 menores, 
    e retorna a média.
    """
    leituras = []
    
    for i in range(amostras):
        ph = await ler_ph_simples(adc_ph)
        leituras.append(ph)
        await asyncio.sleep_ms(200) # time.sleep(0.2)
        
    leituras.sort()
    leituras = leituras[4:-4] # Descarta extremos
    
    if not leituras:
        return 7.0
        
    ph_final = sum(leituras) / len(leituras)
    return round(ph_final, 2)
