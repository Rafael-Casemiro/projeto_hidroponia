from machine import Pin, ADC
import time
import random
import asyncio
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
    """Permite que outras tarefas (ex: nuvem, antes de uma operação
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
PINO_RELE_TDS = 21  # Relé do TDS: acionado em nível ALTO (1 = ligado)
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

# O relé da motobomba está ligado diferente dos outros e aciona em nível
# ALTO (visto em bancada em 02/12/2026: o painel ligava e a bomba desligava).
RELE_MOTOBOMBA_LIGADO = 1
RELE_MOTOBOMBA_DESLIGADO = 0

# O módulo do relé do TDS é acionado em nível alto, ao contrário dos relés dos
# atuadores (confirmado em bancada em 23/11/2026: liga com GPIO21 = 1).
RELE_TDS_LIGADO = 1
RELE_TDS_DESLIGADO = 0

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
        
        # RELÉ DO TDS: começa desligado (sensor sem energia)
        rele_tds = Pin(PINO_RELE_TDS, Pin.OUT, value=RELE_TDS_DESLIGADO)
        
        # Inicializa os relés como saídas em estado DESLIGADO por segurança
        rele_motobomba = Pin(PIN_MOTOBOMBA, Pin.OUT, value=RELE_MOTOBOMBA_DESLIGADO)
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

# ==========================================
# ROTINA DE AUTOMAÇÃO DE NÍVEL
# ==========================================
rotina_bomba_andamento = False
# True enquanto uma bomba dosadora de pH está ligada: nuvem não inicia
# uma reconexão (DNS/TLS bloqueiam o event loop por alguns segundos, o que
# esticaria a dose de pH) nem reinicia a placa nesse intervalo.
dose_ph_em_andamento = False
# Fim do último ciclo da motobomba (a pausa conta daí). None = nenhum ciclo
# ainda desde o boot/entrada no modo automático: o
# primeiro ciclo começa na hora. (Com 0, o relógio do ESP32 — que começa
# perto de zero sem NTP — fazia o primeiro ciclo esperar o intervalo inteiro.)
ultimo_acionamento_bomba = None
_tarefa_bomba = None
DURACAO_BOMBA_SEGUNDOS = 900  # 15 min ligada por ciclo; depois fica parada por intervalo_bomba
DURACAO_DOSE_PH_UP_SEGUNDOS = 2    # 2 s de dose de pH+ por ciclo de ajuste
DURACAO_DOSE_PH_DOWN_SEGUNDOS = 1  # 1 s de dose de pH- por ciclo de ajuste

# Válvula solenoide (reposição de água): com nível baixo fica aberta esse
# tempo, mesmo que a boia volte ao normal antes. Se o nível continuar baixo no
# fim (boia presa, falta de água na entrada), ela só reabre depois que a boia
# indicar nível normal e baixar de novo.
TEMPO_MAX_VALVULA_S = 300  # 5 min
_valvula_aberta_em = None   # time.time() da abertura automática
_valvula_bloqueada = False  # tempo máximo atingido neste evento de nível baixo

# Motobomba no modo AUTOMATICO: com nível baixo ela desliga na hora e não
# começa ciclo novo. Volta com um ciclo novo depois que o nível ficar normal
# por este tempo seguido (evita liga-desliga com a boia oscilando no limite).
TEMPO_NIVEL_NORMAL_PARA_BOMBA_S = 30
_bomba_parada_por_nivel = False
_nivel_normal_desde = None  # time.time() em que o nível voltou ao normal

# Modo MANUAL: tempo máximo que cada atuador fica ligado por um comando do
# painel. A contagem é local, então vale mesmo se o Wi-Fi ou o servidor
# caírem com um relé ligado (o painel deixaria de alcançar a placa).
TEMPO_MAX_MANUAL_S = {
    "bomba_ph_up": 10,
    "bomba_ph_down": 10,
    "valvula": 120,
    "motobomba": 300,
}
_ligado_manual_em = {}  # nome do relé -> time.time() do comando de ligar

# Configuração em vigor, lida do cultivo.json no boot e reaplicada na hora
# em que uma mudança chega da nuvem (aplicar_configuracao) — antes era
# relida a cada 60s pela máquina de estados, que ainda podia estar presa
# numa leitura de pH/TDS.
CONFIG = {
    "modo_auto": False,
    "ph_min": 5.5,
    "ph_max": 6.5,
    "intervalo_bomba_s": 10 * 60,  # pausa entre ciclos da motobomba
}

_RELES_NOMEADOS = (
    ("motobomba", "rele_motobomba"),
    ("valvula", "rele_valvula"),
    ("bomba_ph_up", "rele_ph_up"),
    ("bomba_ph_down", "rele_ph_down"),
)


# O que causou a última mudança de relé: vai junto do estado para o backend
# montar o histórico de acionamentos ("automacao", "manual",
# "limite_manual", "seguranca" ou "inicializacao").
_origem_mudanca = "inicializacao"


def _nivel(pino, ligado):
    """Nível do GPIO que liga ou desliga este relé."""
    if pino is rele_motobomba:
        return RELE_MOTOBOMBA_LIGADO if ligado else RELE_MOTOBOMBA_DESLIGADO
    return RELE_LIGADO if ligado else RELE_DESLIGADO


def _esta_ligado(pino):
    return bool(pino) and pino.value() == _nivel(pino, True)


def estado_atual():
    """Modo e relés como estão de fato na placa — enviado ao backend
    para o painel mostrar o estado real."""
    modulo = globals()
    reles = {}
    for nome, variavel in _RELES_NOMEADOS:
        pino = modulo[variavel]
        reles[nome] = _esta_ligado(pino)
    return {"modo": "AUTOMATICO" if CONFIG["modo_auto"] else "MANUAL", "reles": reles,
            "origem": _origem_mudanca}


def _notificar_estado():
    telemetria.enviar_estado(estado_atual())


def _set_rele(pino, ligado, origem="automacao"):
    """Único ponto de escrita dos 4 relés de atuadores: avisa a nuvem
    quando o estado muda (comando manual, automação ou failsafe)."""
    global _origem_mudanca
    if not pino:
        return
    novo = _nivel(pino, ligado)
    if pino.value() != novo:
        pino.value(novo)
        _origem_mudanca = origem
        _notificar_estado()


def desligar_atuadores():
    """Coloca todos os relés em estado seguro (reboot deliberado, troca de modo)."""
    for pino in (rele_motobomba, rele_valvula, rele_ph_up, rele_ph_down):
        _set_rele(pino, False, "seguranca")
    _ligado_manual_em.clear()
    if rele_tds:
        rele_tds.value(RELE_TDS_DESLIGADO)


def recarregar_config():
    try:
        dados = storage.obter_dados_cultivo()
        sp = dados.get("setpoints", {})
        CONFIG["modo_auto"] = dados.get("modo_operacao", "MANUAL") == "AUTOMATICO"
        CONFIG["ph_min"] = float(sp.get("ph_min", 5.5))
        CONFIG["ph_max"] = float(sp.get("ph_max", 6.5))
        CONFIG["intervalo_bomba_s"] = int(sp.get("intervalo_bomba", 10)) * 60
    except Exception as e:
        print(f"[CONFIG] Erro ao ler configurações: {e}")


def _cancelar_ciclo_bomba():
    if _tarefa_bomba is not None and rotina_bomba_andamento:
        _tarefa_bomba.cancel()  # o finally da rotina desliga a motobomba


def aplicar_configuracao():
    """Chamada pelo nuvem depois de gravar setpoints/modo vindos da
    nuvem. Setpoints valem a partir da próxima decisão da automação; uma
    troca de modo desliga todos os atuadores (inclusive o ciclo da bomba em
    andamento) para o novo modo começar do zero — em AUTOMATICO a automação
    religa o que precisar no segundo seguinte, com um ciclo de bomba novo."""
    global ultimo_acionamento_bomba
    modo_anterior = CONFIG["modo_auto"]
    recarregar_config()
    if CONFIG["modo_auto"] == modo_anterior:
        return
    print(f"[CONFIG] Modo alterado para {'AUTOMATICO' if CONFIG['modo_auto'] else 'MANUAL'}.")
    _cancelar_ciclo_bomba()
    desligar_atuadores()
    ultimo_acionamento_bomba = None
    _notificar_estado()


async def _dosar_ph(rele, duracao_s):
    global dose_ph_em_andamento
    dose_ph_em_andamento = True
    try:
        _set_rele(rele, True)
        await asyncio.sleep(duracao_s)
    finally:
        _set_rele(rele, False)
        dose_ph_em_andamento = False


async def rotina_acionar_bomba():
    global rotina_bomba_andamento, ultimo_acionamento_bomba
    rotina_bomba_andamento = True
    print(f"\n[AUTOMAÇÃO] Motobomba ligada por ciclo automático ({DURACAO_BOMBA_SEGUNDOS // 60} min)...")
    try:
        _set_rele(rele_motobomba, True)
        await asyncio.sleep(DURACAO_BOMBA_SEGUNDOS)
    except Exception as e:
        print(f"[AUTOMAÇÃO] Erro no ciclo da motobomba: {e}")
    finally:
        _set_rele(rele_motobomba, False)
        ultimo_acionamento_bomba = time.time()  # a pausa conta a partir daqui
        print(f"[AUTOMAÇÃO] Motobomba desligada. Próximo ciclo em {CONFIG['intervalo_bomba_s'] // 60} min.")
        rotina_bomba_andamento = False


def _bomba_bloqueada_por_nivel(agora):
    """Desliga a motobomba (e cancela o ciclo) com nível baixo; True enquanto
    ela não pode ligar. Quando o nível fica normal por
    TEMPO_NIVEL_NORMAL_PARA_BOMBA_S seguidos, libera um ciclo novo na hora."""
    global _bomba_parada_por_nivel, _nivel_normal_desde, ultimo_acionamento_bomba
    if sensor_nivel is None:
        return False
    if sensor_nivel.value() == 0:  # nível baixo
        _nivel_normal_desde = None
        if not _bomba_parada_por_nivel:
            _bomba_parada_por_nivel = True
            if _esta_ligado(rele_motobomba):
                print("[AUTOMAÇÃO] Nível baixo — motobomba desligada até o nível normalizar.")
            _set_rele(rele_motobomba, False, "seguranca")
            _cancelar_ciclo_bomba()
        return True
    if not _bomba_parada_por_nivel:
        return False
    if _nivel_normal_desde is None:
        _nivel_normal_desde = agora
    if agora - _nivel_normal_desde < TEMPO_NIVEL_NORMAL_PARA_BOMBA_S:
        return True
    _bomba_parada_por_nivel = False
    _nivel_normal_desde = None
    ultimo_acionamento_bomba = None  # ciclo novo na hora
    print("[AUTOMAÇÃO] Nível normalizado — motobomba liberada.")
    return False


def _resetar_bloqueio_bomba():
    global _bomba_parada_por_nivel, _nivel_normal_desde
    _bomba_parada_por_nivel = False
    _nivel_normal_desde = None


def _resetar_valvula():
    global _valvula_aberta_em, _valvula_bloqueada
    _valvula_aberta_em = None
    _valvula_bloqueada = False


def _controlar_valvula():
    """Válvula solenoide no modo AUTOMATICO: com nível baixo ela abre e fica
    aberta TEMPO_MAX_VALVULA_S, mesmo que a boia volte a marcar nível normal
    antes. Se ao fim desse tempo o nível ainda estiver baixo (boia presa, falta
    de água na entrada), ela fica fechada até a boia indicar nível normal e
    baixar de novo (um acionamento por evento de nível baixo)."""
    global _valvula_aberta_em, _valvula_bloqueada
    if rele_valvula is None or sensor_nivel is None:
        return
    nivel_baixo = sensor_nivel.value() == 0
    agora = time.time()

    if _valvula_aberta_em is not None:  # enchimento em andamento
        if agora - _valvula_aberta_em < TEMPO_MAX_VALVULA_S:
            if not _esta_ligado(rele_valvula):
                _set_rele(rele_valvula, True)
            return
        _set_rele(rele_valvula, False)
        _valvula_aberta_em = None
        _valvula_bloqueada = nivel_baixo
        if nivel_baixo:
            print(f"[AUTOMAÇÃO] Válvula solenoide FECHADA - {TEMPO_MAX_VALVULA_S // 60} min "
                  "aberta e o nível continua baixo. Só reabre depois que o nível normalizar.")
        else:
            print(f"[AUTOMAÇÃO] Válvula solenoide FECHADA - {TEMPO_MAX_VALVULA_S // 60} min de enchimento concluídos.")
        return

    if not nivel_baixo:
        _valvula_bloqueada = False
        if _esta_ligado(rele_valvula):
            _set_rele(rele_valvula, False)
        return

    if _valvula_bloqueada:
        if _esta_ligado(rele_valvula):  # não deveria acontecer; garante o bloqueio
            _set_rele(rele_valvula, False)
        return

    _set_rele(rele_valvula, True)
    _valvula_aberta_em = agora
    print(f"[AUTOMAÇÃO] Válvula solenoide ABERTA - nível baixo (fica aberta {TEMPO_MAX_VALVULA_S // 60} min)")


def _verificar_limites_manuais():
    """Modo MANUAL: desliga o atuador que passou do tempo máximo desde o
    comando de ligar do painel (TEMPO_MAX_MANUAL_S)."""
    if not _ligado_manual_em:
        return
    agora = time.time()
    pinos = {"motobomba": rele_motobomba, "valvula": rele_valvula,
             "bomba_ph_up": rele_ph_up, "bomba_ph_down": rele_ph_down}
    for nome, ligado_em in list(_ligado_manual_em.items()):
        pino = pinos[nome]
        if not _esta_ligado(pino):
            del _ligado_manual_em[nome]  # já desligado por outro caminho
        elif agora - ligado_em >= TEMPO_MAX_MANUAL_S[nome]:
            del _ligado_manual_em[nome]
            _set_rele(pino, False, "limite_manual")
            print(f"[RELES] {nome} desligado: tempo máximo do modo manual "
                  f"({TEMPO_MAX_MANUAL_S[nome]} s) atingido.")


async def loop_automacao():
    """Task própria (1s) para válvula por nível e ciclo da motobomba: antes
    isso rodava no topo da máquina de estados de sensores, que fica até
    ~70s presa nas esperas de leitura de pH/TDS sem reagir ao nível."""
    global ultimo_acionamento_bomba, _tarefa_bomba
    print("[AUTOMAÇÃO] Loop de automação iniciado.")
    while True:
        try:
            if CONFIG["modo_auto"]:
                _controlar_valvula()

                # Motobomba: liga de novo depois de ficar intervalo_bomba
                # minutos parada (contados do fim do ciclo anterior), mas
                # nunca com o nível do reservatório baixo.
                agora = time.time()
                if _bomba_bloqueada_por_nivel(agora):
                    pass
                elif not rotina_bomba_andamento and (
                    ultimo_acionamento_bomba is None
                    or agora - ultimo_acionamento_bomba >= CONFIG["intervalo_bomba_s"]
                ):
                    ultimo_acionamento_bomba = agora
                    _tarefa_bomba = asyncio.create_task(rotina_acionar_bomba())
            else:
                _resetar_valvula()
                _resetar_bloqueio_bomba()
                _verificar_limites_manuais()
        except Exception as e:
            print(f"[AUTOMAÇÃO] Erro no loop de automação: {e}")
        await asyncio.sleep(1)

async def atualizar_leituras_cache():
    """
    Máquina de estados para escalonamento assíncrono de leituras.
    Controla o tempo independentemente para cada sensor garantindo estabilidade e logs corretos.
    """
    global CACHE_SENSORES, adc_tds, ds_sensor_inst, roms_inst
    import gc
    
    # Delay de boot para rede estabilizar
    await asyncio.sleep(10)
    
    INTERVALO_PH = 900  # 15 minutos em segundos
    INTERVALO_TDS = 60  # 1 minuto em segundos

    ultimo_ts_ph = 0
    ultimo_ts_tds = 0
    ultimo_ts_telemetria = 0
    INTERVALO_TELEMETRIA = 60  # segundos — igual ao INTERVALO_TDS, o mais curto dos dois
    # (< INTERVALO_TDS fazia o mesmo valor em cache ser publicado 2x antes da próxima leitura)

    # Válvula e motobomba ficam em loop_automacao(); aqui só sobram as
    # leituras e a dosagem de pH, que depende da leitura recém-feita.
    while True:
        agora = time.time()

        try:
            # =========================================================
            # ESTADO 1: LEITURA DE PH (A cada 15 min)
            # =========================================================
            if agora - ultimo_ts_ph >= INTERVALO_PH or ultimo_ts_ph == 0:
                print("\n" + "="*40)
                print(f"[SENSORS] [SCHEDULER] Iniciando leitura agendada de pH ({INTERVALO_PH//60} min)...")
                
                # REGRA 2: TDS DEVE estar desligado
                if rele_tds:
                    rele_tds.value(RELE_TDS_DESLIGADO)
                    
                print("[SENSORS] Relé do TDS desativado. Aguardando 30s para estabilização da água...")
                await asyncio.sleep(30)
                
                ph_lido = await ler_ph()
                CACHE_SENSORES["ph"] = ph_lido
                ultimo_ts_ph = time.time()
                print(f"[SENSORS] ✅ Leitura de pH concluída e cacheada: {ph_lido}")

                # ── Dosagem automática de pH ──────────────────────────
                if CONFIG["modo_auto"] and isinstance(ph_lido, float):
                    ph_min_set = CONFIG["ph_min"]
                    ph_max_set = CONFIG["ph_max"]
                    nivel_ok = sensor_nivel is None or sensor_nivel.value() == 1
                    if not nivel_ok:
                        print("[AUTOMAÇÃO] Dosagem ignorada — nível de água baixo.")
                    elif ph_lido < ph_min_set:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} abaixo de {ph_min_set} — dosando pH+...")
                        if rele_ph_up:
                            await _dosar_ph(rele_ph_up, DURACAO_DOSE_PH_UP_SEGUNDOS)
                        print(f"[AUTOMAÇÃO] Dose pH+ concluída ({DURACAO_DOSE_PH_UP_SEGUNDOS}s).")
                    elif ph_lido > ph_max_set:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} acima de {ph_max_set} — dosando pH-...")
                        if rele_ph_down:
                            await _dosar_ph(rele_ph_down, DURACAO_DOSE_PH_DOWN_SEGUNDOS)
                        print(f"[AUTOMAÇÃO] Dose pH- concluída ({DURACAO_DOSE_PH_DOWN_SEGUNDOS}s).")
                    else:
                        print(f"[AUTOMAÇÃO] pH {ph_lido} dentro da faixa [{ph_min_set}–{ph_max_set}]. OK.")

                # A leitura gera os objetos temporários do ciclo: coleta
                # aqui, uma vez por leitura, em vez de a cada segundo.
                gc.collect()

            # =========================================================
            # ESTADO 2: LEITURA DE TDS E TEMPERATURA (A cada 1 min)
            # =========================================================
            agora = time.time() # Atualiza o tempo caso a etapa do pH tenha demorado
            if agora - ultimo_ts_tds >= INTERVALO_TDS or ultimo_ts_tds == 0:
                print("\n" + "-"*40)
                print(f"[SENSORS] [SCHEDULER] Iniciando leitura agendada de TDS/Temp ({INTERVALO_TDS} s)...")
                
                # REGRA 1: RELÉ LIGADO apenas antes da leitura
                if rele_tds:
                    rele_tds.value(RELE_TDS_LIGADO)
                    
                print("[SENSORS] Relé do TDS ativado. Aguardando 10s de estabilização (conforme snippet)...")
                await asyncio.sleep(10)
                
                # Leitura de Hardware via ADC direto
                if adc_tds:
                    temp_real, ec_real, tds_real = await medir_tds_estavel(adc_tds, ds_sensor_inst, roms_inst)
                    
                    # REGRA 1: RELÉ DESLIGADO imediatamente após leitura
                    if rele_tds:
                        rele_tds.value(RELE_TDS_DESLIGADO)
                        
                    # Armazena os novos dados no Cache Global
                    CACHE_SENSORES["temperatura"] = round(temp_real, 1) if temp_real else CACHE_SENSORES["temperatura"]
                    if ec_real is not None:
                        CACHE_SENSORES["ce"] = round(ec_real, 3)
                        CACHE_SENSORES["tds"] = round(tds_real, 0)
                    else:
                        print("⚠️ [AVISO] Falha ao ler TDS. Reutilizando valor do cache...")
                        
                elif MODO_SIMULACAO:
                    if rele_tds:
                        rele_tds.value(RELE_TDS_DESLIGADO)
                    CACHE_SENSORES["ce"] = round(random.uniform(1.8, 2.2), 3)
                    CACHE_SENSORES["tds"] = round(CACHE_SENSORES["ce"] * 500, 0)
                    CACHE_SENSORES["temperatura"] = round(random.uniform(23.5, 25.0), 1)

                ultimo_ts_tds = time.time()
                print(f"[SENSORS] ✅ Leitura TDS concluída: CE={CACHE_SENSORES['ce']} | TDS={CACHE_SENSORES.get('tds')}ppm | Temp={CACHE_SENSORES['temperatura']}°C")
                gc.collect()

            # Atualiza o timestamp de saúde do sensor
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

            # REGRA 4: Sleep não bloqueante curtíssimo apenas para não travar a CPU e permitir outras tasks (ex: loop_nuvem)
            await asyncio.sleep(1)

        except Exception as e:
            print(f"[ERRO CRÍTICO] Falha na state machine de sensores: {e}")
            # Failsafe: garante todos os relés críticos desligados
            if rele_tds:
                rele_tds.value(RELE_TDS_DESLIGADO)
            _set_rele(rele_ph_up, False, "seguranca")
            _set_rele(rele_ph_down, False, "seguranca")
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
        return "ATIVO" if _esta_ligado(pino_obj) else "INATIVO"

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

    acao = "LIGADO" if comando_ligar else "DESLIGADO"
    # Em AUTOMATICO a automação é dona dos relés: um acionamento manual
    # brigaria com ela (ex: válvula religada/desligada no segundo seguinte)
    # ou ficaria ligado sem ninguém desligar (dosadoras). O backend já
    # recusa; esta checagem é a segunda barreira, na própria placa.
    if CONFIG["modo_auto"]:
        print(f"[RELES] Comando ignorado em modo AUTOMATICO: {nome_rele} -> {acao}")
        _notificar_estado()
        return False, "Dispositivo em modo AUTOMATICO."

    _set_rele(pino, comando_ligar, "manual")
    if comando_ligar:
        # Um novo "ligar" com o relé já ligado não estende o prazo.
        _ligado_manual_em.setdefault(nome_rele, time.time())
    else:
        _ligado_manual_em.pop(nome_rele, None)
    _notificar_estado()  # confirma ao painel mesmo se o relé já estava assim
    print(f"[RELES] Comando recebido: {nome_rele} -> {acao}")

    return True, f"{nome_rele} foi {acao} com sucesso."
