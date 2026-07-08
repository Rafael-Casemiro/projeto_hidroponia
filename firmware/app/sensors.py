from machine import Pin, ADC
import time
import random
import asyncio
import network
from app import logger
from app import storage
from app import telemetria
from app.drivers.ph_sensor import obter_ph_estavel
from app.drivers.tds_sensor import init_hardware, medir_tds_estavel

# ==========================================
# CONFIGURAÇÃO DE AMBIENTE
# ==========================================
MODO_SIMULACAO = False

# ==========================================
# WATCHDOG TIMER
# ==========================================
_wdt = None

def iniciar_wdt(timeout_ms=8000):
    global _wdt
    if MODO_SIMULACAO:
        print("[WDT] Modo simulação — WDT desativado.")
        return
    try:
        from machine import WDT
        _wdt = WDT(timeout=timeout_ms)
        print(f"[WDT] Watchdog Timer iniciado (timeout: {timeout_ms // 1000}s).")
    except Exception as e:
        print(f"[WDT] Falha ao iniciar WDT: {e}")

def alimentar_wdt():
    """Permite que outras tarefas (ex: mqtt_client, antes de uma operação
    bloqueante conhecida como o handshake TLS) alimentem o WDT sob demanda,
    sem esperar o próximo ciclo de loop_wdt()."""
    if _wdt:
        _wdt.feed()

async def loop_wdt():
    """Task dedicada: alimenta o WDT a cada 2s. Se o event loop travar, o ESP32 reinicia."""
    print("[WDT] Loop de alimentação iniciado.")
    while True:
        if _wdt:
            _wdt.feed()
        await asyncio.sleep(2)

# ==========================================
# MAPEAMENTO DE PINOS (Hardware Config)
# ==========================================
PINO_PH = 34
PINO_RELE_TDS = 21  # Relay for TDS (0 = ON, 1 = OFF)
PINO_ADC_TDS = 35
PINO_NIVEL = 27     # Sensor de Nível (Chave Boia PH2 90 graus)

# Relés
PIN_MOTOBOMBA = 25
PIN_VALVULA = 26
PIN_PH_UP = 32      # Bomba dosadora pH+ (eleva pH)
PIN_PH_DOWN = 13    # Bomba dosadora pH- (reduz pH)

# Configuração Lógica dos Relés
RELE_LIGADO = 0
RELE_DESLIGADO = 1

# ==========================================
# INICIALIZAÇÃO DO HARDWARE
# ==========================================
adc_ph = None
adc_tds = None
ds_sensor_inst = None
roms_inst = None
rele_tds = None

# Instâncias dos Relés
rele_motobomba = None
rele_valvula = None
rele_ph_up = None
rele_ph_down = None
sensor_nivel = None

if not MODO_SIMULACAO:
    # 1. Configura o ADC do pH, ADC do TDS, Mosfet e os Relés
    try:
        adc_ph = ADC(Pin(PINO_PH))
        adc_ph.atten(ADC.ATTN_11DB)
        adc_ph.width(ADC.WIDTH_12BIT)
        
        adc_tds = ADC(Pin(PINO_ADC_TDS))
        adc_tds.atten(ADC.ATTN_11DB)
        adc_tds.width(ADC.WIDTH_12BIT)
        
        # RELÉ DO TDS: Liga com 0, Desliga com 1
        rele_tds = Pin(PINO_RELE_TDS, Pin.OUT, value=1) 
        
        # Inicializa os relés como saídas em estado DESLIGADO por segurança
        rele_motobomba = Pin(PIN_MOTOBOMBA, Pin.OUT, value=RELE_DESLIGADO)
        rele_valvula = Pin(PIN_VALVULA, Pin.OUT, value=RELE_DESLIGADO)
        rele_ph_up = Pin(PIN_PH_UP, Pin.OUT, value=RELE_DESLIGADO)
        rele_ph_down = Pin(PIN_PH_DOWN, Pin.OUT, value=RELE_DESLIGADO)
        
        # Inicializa o Sensor de Nível (Boia) com Pull-Up interno
        sensor_nivel = Pin(PINO_NIVEL, Pin.IN, Pin.PULL_UP)
    except Exception as e:
        print(f"[ERRO] Falha ao configurar Pinos ADC/Mosfet/Relés: {e}")

    # 2. Inicializa Driver de Temperatura (DS18B20)
    try:
        ds_sensor_inst, roms_inst = init_hardware()
    except Exception as e:
        print(f"[ERRO] Falha crítica ao iniciar drivers TDS/Temp: {e}")

# ==========================================
# FUNÇÕES DE LEITURA (Sensores)
# ==========================================

# ==========================================
# FILTRAGEM DIGITAL (Moving Average)
# ==========================================
TAMANHO_MEDIA = 5
# Transformando buffers em um dicionário de estado para evitar erros de escopo global
SENSORS_STATE = {
    "buffer_ph": [],
    "buffer_ce": []
}

def calcular_media(buffer_name, nova_leitura):
    buffer = SENSORS_STATE[buffer_name]
    buffer.append(nova_leitura)
    if len(buffer) > TAMANHO_MEDIA:
        buffer.pop(0)
    return round(sum(buffer) / len(buffer), 2)

async def ler_ph():
    if MODO_SIMULACAO:
        leitura = round(random.uniform(6.0, 6.5), 2)
        return calcular_media("buffer_ph", leitura)

    if adc_ph:
        valor_ph = await obter_ph_estavel(adc_ph)
        return calcular_media("buffer_ph", valor_ph)
    return 7.0

def ler_ce():
    if MODO_SIMULACAO:
        leitura = round(random.uniform(1.8, 2.2), 2)
        return calcular_media("buffer_ce", leitura)
    return 0.0

def ler_temperatura():
    if MODO_SIMULACAO:
        return round(random.uniform(23.5, 25.0), 1)
    return 24.5

# Cache global para evitar travamentos da API
CACHE_SENSORES = {
    "ph": 0.0,
    "ce": 0.0,
    "temperatura": 0.0,
    "ultima_atualizacao": 0
}

def wifi_off():
    """Desliga interface de rede para evitar ruído e disputa de hardware."""
    try:
        wlan = network.WLAN(network.STA_IF)
        if wlan.active():
            print("\n[SISTEMA] 🔌 Desligando Wi-Fi temporariamente para leitura I2C isolada...")
            wlan.active(False)
    except Exception as e:
        print(f"Erro ao desligar Wi-Fi: {e}")

def wifi_on():
    """Religa a interface de rede e reconecta."""
    try:
        wlan = network.WLAN(network.STA_IF)
        if not wlan.active():
            print("[SISTEMA] 📡 Religando Wi-Fi...")
            wlan.active(True)
            # Aguarda reconexão automática do ESP32 por até 10 segundos
            for _ in range(20):
                if wlan.isconnected():
                    print("[SISTEMA] ✅ Wi-Fi reconectado com sucesso.")
                    break
                time.sleep(0.5)
            else:
                print("[AVISO] Wi-Fi ativo, mas demorou a reconectar automaticamente.")
    except Exception as e:
        print(f"Erro ao religar Wi-Fi: {e}")

# ==========================================
# ROTINA DE AUTOMAÇÃO DE NÍVEL
# ==========================================
rotina_bomba_andamento = False
ultimo_acionamento_bomba = 0
DURACAO_BOMBA_SEGUNDOS = 300  # 5 min de irrigação por ciclo
DURACAO_DOSE_PH_SEGUNDOS = 3  # 3 s de dose por ciclo de ajuste


async def rotina_acionar_bomba():
    global rotina_bomba_andamento
    rotina_bomba_andamento = True
    print(f"\n[AUTOMAÇÃO] Motobomba ligada por ciclo automático ({DURACAO_BOMBA_SEGUNDOS // 60} min)...")
    try:
        if rele_motobomba:
            rele_motobomba.value(RELE_LIGADO)
        await asyncio.sleep(DURACAO_BOMBA_SEGUNDOS)
    except Exception as e:
        print(f"[AUTOMAÇÃO] Erro no ciclo da motobomba: {e}")
    finally:
        if rele_motobomba:
            rele_motobomba.value(RELE_DESLIGADO)
        print("[AUTOMAÇÃO] Motobomba desligada. Aguardando próximo ciclo.")
        rotina_bomba_andamento = False

async def atualizar_leituras_cache():
    """
    Máquina de estados para escalonamento assíncrono de leituras.
    Controla o tempo independentemente para cada sensor garantindo estabilidade e logs corretos.
    """
    global CACHE_SENSORES, ultimo_log, adc_tds, ds_sensor_inst, roms_inst, ultimo_acionamento_bomba, rotina_bomba_andamento
    import gc
    
    # Delay de boot para rede estabilizar
    await asyncio.sleep(10)
    
    INTERVALO_PH = 300  # 15 minutos em segundos
    INTERVALO_TDS = 60  # 1 minuto em segundos

    ultimo_ts_ph = 0
    ultimo_ts_tds = 0
    ultimo_ts_telemetria = 0
    INTERVALO_TELEMETRIA = 30  # segundos

    # Cache de configurações (evita leitura de disco a cada segundo)
    ultimo_refresh_config = 0
    INTERVALO_REFRESH_CONFIG = 60
    modo_auto = False
    intervalo_bomba_s = 15 * 60
    ph_min_set = 5.5
    ph_max_set = 6.5

    while True:
        gc.collect()
        agora = time.time()

        try:
            # Atualiza configurações do storage a cada 60s
            if agora - ultimo_refresh_config >= INTERVALO_REFRESH_CONFIG or ultimo_refresh_config == 0:
                try:
                    config = storage.obter_dados_cultivo()
                    modo_auto = config.get("modo_operacao", "MANUAL") == "AUTOMATICO"
                    _sp = config.get("setpoints", {})
                    intervalo_bomba_s = int(_sp.get("intervalo_bomba", 15)) * 60
                    ph_min_set = float(_sp.get("ph_min", 5.5))
                    ph_max_set = float(_sp.get("ph_max", 6.5))
                    ultimo_refresh_config = agora
                except Exception as e:
                    print(f"[CONFIG] Erro ao ler configurações: {e}")

            # =========================================================
            # ESTADO 0: AUTOMAÇÃO (válvula por nível + bomba por timer)
            # =========================================================
            if modo_auto:
                # Válvula solenoide: abre quando nível baixo, fecha quando OK
                if rele_valvula is not None and sensor_nivel is not None:
                    if sensor_nivel.value() == 0:
                        if rele_valvula.value() != RELE_LIGADO:
                            rele_valvula.value(RELE_LIGADO)
                            print("[AUTOMAÇÃO] Válvula solenoide ABERTA - nível baixo")
                    else:
                        if rele_valvula.value() != RELE_DESLIGADO:
                            rele_valvula.value(RELE_DESLIGADO)
                            print("[AUTOMAÇÃO] Válvula solenoide FECHADA - nível normalizado")

                # Motobomba: dispara a cada intervalo_bomba minutos
                if not rotina_bomba_andamento:
                    if agora - ultimo_acionamento_bomba >= intervalo_bomba_s:
                        asyncio.create_task(rotina_acionar_bomba())
                        ultimo_acionamento_bomba = agora

            # =========================================================
            # ESTADO 1: LEITURA DE PH (A cada 15 min)
            # =========================================================
            if agora - ultimo_ts_ph >= INTERVALO_PH or ultimo_ts_ph == 0:
                print("\n" + "="*40)
                print(f"[SENSORS] [SCHEDULER] Iniciando leitura agendada de pH ({INTERVALO_PH//60} min)...")
                
                # REGRA 2: TDS DEVE estar desligado
                if rele_tds:
                    rele_tds.value(1) # 1 = DESLIGADO no Relé
                    
                print("[SENSORS] Relé do TDS desativado. Aguardando 30s para estabilização da água...")
                await asyncio.sleep(30)
                
                ph_lido = await ler_ph()
                CACHE_SENSORES["ph"] = ph_lido
                ultimo_ts_ph = time.time()
                print(f"[SENSORS] ✅ Leitura de pH concluída e cacheada: {ph_lido}")

                # ── Dosagem automática de pH ──────────────────────────
                if modo_auto and isinstance(ph_lido, float):
                    nivel_ok = sensor_nivel is None or sensor_nivel.value() == 1
                    if not nivel_ok:
                        print("[AUTOMAÇÃO] Dosagem ignorada — nível de água baixo.")
                    elif ph_lido < ph_min_set:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} abaixo de {ph_min_set} — dosando pH+...")
                        if rele_ph_up:
                            rele_ph_up.value(RELE_LIGADO)
                            await asyncio.sleep(DURACAO_DOSE_PH_SEGUNDOS)
                            rele_ph_up.value(RELE_DESLIGADO)
                        print(f"[AUTOMAÇÃO] Dose pH+ concluída ({DURACAO_DOSE_PH_SEGUNDOS}s).")
                    elif ph_lido > ph_max_set:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} acima de {ph_max_set} — dosando pH-...")
                        if rele_ph_down:
                            rele_ph_down.value(RELE_LIGADO)
                            await asyncio.sleep(DURACAO_DOSE_PH_SEGUNDOS)
                            rele_ph_down.value(RELE_DESLIGADO)
                        print(f"[AUTOMAÇÃO] Dose pH- concluída ({DURACAO_DOSE_PH_SEGUNDOS}s).")
                    else:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} dentro da faixa [{ph_min_set}–{ph_max_set}]. OK.")

            # =========================================================
            # ESTADO 2: LEITURA DE TDS E TEMPERATURA (A cada 1 min)
            # =========================================================
            agora = time.time() # Atualiza o tempo caso a etapa do pH tenha demorado
            if agora - ultimo_ts_tds >= INTERVALO_TDS or ultimo_ts_tds == 0:
                print("\n" + "-"*40)
                print(f"[SENSORS] [SCHEDULER] Iniciando leitura agendada de TDS/Temp ({INTERVALO_TDS} s)...")
                
                # REGRA 1: RELÉ LIGADO apenas antes da leitura
                if rele_tds:
                    rele_tds.value(0) # 0 = LIGADO no Relé
                    
                print("[SENSORS] Relé do TDS ativado. Aguardando 10s de estabilização (conforme snippet)...")
                await asyncio.sleep(10)
                
                # Leitura de Hardware via ADC direto
                if adc_tds:
                    temp_real, ec_real, tds_real = await medir_tds_estavel(adc_tds, ds_sensor_inst, roms_inst)
                    
                    # REGRA 1: RELÉ DESLIGADO imediatamente após leitura
                    if rele_tds:
                        rele_tds.value(1) # 1 = DESLIGADO no Relé
                        
                    # Armazena os novos dados no Cache Global
                    CACHE_SENSORES["temperatura"] = round(temp_real, 1) if temp_real else CACHE_SENSORES["temperatura"]
                    if ec_real is not None:
                        CACHE_SENSORES["ce"] = round(ec_real, 3)
                        CACHE_SENSORES["tds"] = round(tds_real, 0)
                    else:
                        print("⚠️ [AVISO] Falha ao ler TDS. Reutilizando valor do cache...")
                        
                elif MODO_SIMULACAO:
                    if rele_tds:
                        rele_tds.value(1)
                    CACHE_SENSORES["ce"] = round(random.uniform(1.8, 2.2), 3)
                    CACHE_SENSORES["tds"] = round(CACHE_SENSORES["ce"] * 500, 0)
                    CACHE_SENSORES["temperatura"] = round(random.uniform(23.5, 25.0), 1)

                ultimo_ts_tds = time.time()
                print(f"[SENSORS] ✅ Leitura TDS concluída: CE={CACHE_SENSORES['ce']} | TDS={CACHE_SENSORES['tds']}ppm | Temp={CACHE_SENSORES['temperatura']}°C")

            # Atualiza o timestamp de saúde do sensor e processa o LOGGER
            CACHE_SENSORES["ultima_atualizacao"] = time.time()
            agora = time.time()

            if agora - ultimo_ts_telemetria >= INTERVALO_TELEMETRIA:
                if CACHE_SENSORES["ph"] != 0.0 or CACHE_SENSORES["temperatura"] != 0.0:
                    telemetria.enviar_telemetria({
                        "ph": CACHE_SENSORES["ph"],
                        "ce": CACHE_SENSORES["ce"],
                        "tds": CACHE_SENSORES.get("tds"),
                        "temperatura": CACHE_SENSORES["temperatura"],
                        "nivel": obter_nivel_str(),
                    })
                ultimo_ts_telemetria = agora

            if agora - ultimo_log >= INTERVALO_LOG:
                t_struct = time.localtime(agora)
                data_formatada = "{:02d}/{:02d}/{} - {:02d}:{:02d}".format(
                    t_struct[2], t_struct[1], t_struct[0], t_struct[3], t_struct[4]
                )
                # O logger irá gravar os dados atuais (novos ou cacheados dependendo da frequência)
                logger.registrar_leitura(data_formatada, CACHE_SENSORES["ph"], CACHE_SENSORES["ce"], CACHE_SENSORES["temperatura"], 0.0)
                ultimo_log = agora
                print(f"[LOGGER] Registro gravado: {data_formatada}")

            # REGRA 4: Sleep não bloqueante curtíssimo apenas para não travar a CPU e permitir outras tasks (Microdot web server)
            await asyncio.sleep(1)

        except Exception as e:
            print(f"[ERRO CRÍTICO] Falha na state machine de sensores: {e}")
            # Failsafe: garante todos os relés críticos desligados
            if rele_tds:
                rele_tds.value(1)
            if rele_ph_up:
                rele_ph_up.value(RELE_DESLIGADO)
            if rele_ph_down:
                rele_ph_down.value(RELE_DESLIGADO)
            await asyncio.sleep(5)

def obter_nivel_str():
    """Lógica do Sensor de Nível (Leitura Instantânea Digital).

    Na boia PH2 90º com Pull-Up: quando a boia desce (sem água), o circuito
    se abre (HIGH = 1); quando a boia sobe (com água), o circuito se fecha
    pro GND (LOW = 0). Pode inverter aqui se a instalação mecânica for diferente.
    """
    if sensor_nivel is None:
        return "OK"
    return "VAZIO" if sensor_nivel.value() == 0 else "CHEIO"

def obter_todas_leituras():
    """Retorna os dados do cache instantaneamente sem tocar no disco"""
    ph_val = CACHE_SENSORES["ph"]
    ce_val = CACHE_SENSORES["ce"]
    tds_val = CACHE_SENSORES.get("tds", 0.0)
    temp_val = CACHE_SENSORES["temperatura"]
    
    # Durante a inicialização (antes da primeira leitura), exibe "Lendo..."
    if ph_val == 0.0 and temp_val == 0.0:
        ph_val = "Lendo..."
        ce_val = "Lendo..."
        tds_val = "Lendo..."
        temp_val = "Lendo..."

    nivel_val = obter_nivel_str()

    dados = {
        "ph": ph_val,
        "ce": ce_val,
        "tds": tds_val,
        "temperatura": temp_val,
        "nivel": nivel_val
    }
    return dados

def obter_estado_reles():
    """
    Retorna o estado real dos relés lendo os pinos físicos.
    """
    if MODO_SIMULACAO:
        return [
            {"nome": "motobomba", "status": "ATIVO"},
            {"nome": "valvula", "status": "INATIVO"},
            {"nome": "bomba_ph_up", "status": "INATIVO"},
            {"nome": "bomba_ph_down", "status": "INATIVO"}
        ]

    def status_str(pino_obj):
        if not pino_obj: return "INATIVO"
        return "ATIVO" if pino_obj.value() == RELE_LIGADO else "INATIVO"

    return [
        {"nome": "motobomba", "status": status_str(rele_motobomba)},
        {"nome": "valvula", "status": status_str(rele_valvula)},
        {"nome": "bomba_ph_up", "status": status_str(rele_ph_up)},
        {"nome": "bomba_ph_down", "status": status_str(rele_ph_down)}
    ]

def acionar_rele(nome_rele, comando_ligar):
    """
    Controla fisicamente o pino correspondente ao relé solicitado.
    """
    mapa_reles = {
        "motobomba": rele_motobomba,
        "valvula": rele_valvula,
        "bomba_ph_up": rele_ph_up,
        "bomba_ph_down": rele_ph_down
    }
    
    pino = mapa_reles.get(nome_rele)
    if not pino:
        return False, f"Relé '{nome_rele}' não reconhecido."

    novo_estado = RELE_LIGADO if comando_ligar else RELE_DESLIGADO
    pino.value(novo_estado)
    
    acao = "LIGADO" if comando_ligar else "DESLIGADO"
    print(f"[RELES] Comando recebido: {nome_rele} -> {acao}")
    
    return True, f"{nome_rele} foi {acao} com sucesso."

# Variáveis globais para o log
ultimo_log = 0
INTERVALO_LOG = 60

def obter_historico_leituras(n_leituras=10):
    historico_real = logger.ler_ultimas_linhas(n_leituras)
    if historico_real:
        return historico_real
    return []
