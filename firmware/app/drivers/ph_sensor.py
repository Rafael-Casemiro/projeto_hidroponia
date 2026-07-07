# Driver para Sensor de pH
import asyncio

# === DADOS DE CALIBRAÇÃO (Conforme Snippet do Usuário) ===
PH_M = -6.5333944
PH_B = 18.841526

async def ler_ph_simples(adc_ph):
    """Faz uma leitura de 50 amostras do ADC e retorna 1 valor de pH"""
    soma_tensao = 0
    for _ in range(50):
        leitura = adc_ph.read()
        tensao = (leitura / 4095.0) * 3.3
        soma_tensao += tensao
        await asyncio.sleep_ms(5)
        
    v_media = soma_tensao / 50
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
