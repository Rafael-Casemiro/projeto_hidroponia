import asyncio
import gc
import network
import socket
import ssl
import time
import ujson

try:
    import device_config
except ImportError:
    device_config = None

_sock = None
_endereco = None  # resultado do getaddrinfo reaproveitado entre reconexões
_ultimo_ping = 0
_ultimo_dado_recebido = 0
_telemetria_pendente = None
_estado_pendente = None

_TIMEOUT_MS = 10000          # prazo para ler/escrever UM pacote inteiro
_KEEPALIVE_S = 30
_INTERVALO_PING_S = 15       # bem menor que o keepalive
_LIMITE_INATIVIDADE_S = 40   # ~2 PINGRESP perdidos + margem
_BACKOFF_MIN_S = 5
_BACKOFF_MAX_S = 300
_FALHAS_MEMORIA_PARA_REBOOT = 3
_LIMITE_SEM_NUVEM_S = 3600   # último recurso: 1h sem broker (Wi-Fi ou MQTT)
_INTERVALO_RECONECTAR_WIFI_S = 60
_INTERVALO_LOG_MEMORIA_S = 300

# Erros que o próprio socket usa para dizer "agora não, tente de novo":
# EAGAIN, ETIMEDOUT, EINPROGRESS e MBEDTLS_ERR_SSL_WANT_READ/WANT_WRITE.
_ERROS_TRANSITORIOS = (11, 110, 115, -0x6900, -0x6880)

# Falhas de alocação (ENOMEM e *_ALLOC_FAILED do mbedTLS) e
# MBEDTLS_ERR_RSA_PUBLIC_FAILED, que nesta placa já foi observado como
# sintoma de falta de RAM contígua no handshake (ver loop_mqtt).
_ERROS_MEMORIA = (12, -0x7F00, -0x0010, -0x4280, -0x2880, -0x3F80, -0x4D80, -0x6180)

_PINGREQ = b"\xc0\x00"
_TAM_BUF_TX = 256
_buf_tx = bytearray(_TAM_BUF_TX)  # PUBLISH montado aqui, sem concatenar bytes
_buf_cab = bytearray(1)           # leitura de cabeçalho byte a byte

if device_config is not None:
    _prefixo = "devices/" + device_config.DEVICE_ID
    _T_STATUS = (_prefixo + "/status").encode()
    _T_TELEMETRIA = (_prefixo + "/telemetria").encode()
    _T_ESTADO = (_prefixo + "/estado").encode()
    _T_COMANDO = (_prefixo + "/comando").encode()
    _T_CONFIG_SETPOINTS = (_prefixo + "/config/setpoints").encode()
    _T_CONFIG_MODO = (_prefixo + "/config/modo_operacao").encode()
    del _prefixo

# ==========================================
# CODIFICAÇÃO/DECODIFICAÇÃO DE PACOTES MQTT 3.1.1
# (funções puras — sem I/O — testáveis fora do hardware)
# ==========================================


def _codificar_string(texto):
    dados = texto.encode() if isinstance(texto, str) else texto
    return len(dados).to_bytes(2, "big") + dados


def _codificar_comprimento_restante(comprimento):
    saida = bytearray()
    while True:
        byte = comprimento % 128
        comprimento //= 128
        if comprimento > 0:
            byte |= 0x80
        saida.append(byte)
        if comprimento == 0:
            break
    return bytes(saida)


def _montar_connect(device_id, device_secret, topico_status, keepalive_s):
    protocolo = _codificar_string("MQTT")
    nivel_protocolo = bytes([4])  # MQTT 3.1.1

    # Connect flags: bit7 username, bit6 password, bit5 will retain,
    # bit4-3 will qos (00), bit2 will flag, bit1 clean session, bit0 reservado.
    flags = 0x02 | 0x04 | 0x20 | 0x40 | 0x80
    connect_flags = bytes([flags])
    keepalive = keepalive_s.to_bytes(2, "big")

    variavel = protocolo + nivel_protocolo + connect_flags + keepalive
    will_mensagem = b"offline"
    payload = (
        _codificar_string(device_id)
        + _codificar_string(topico_status)
        + len(will_mensagem).to_bytes(2, "big") + will_mensagem
        + _codificar_string(device_id)
        + _codificar_string(device_secret)
    )
    corpo = variavel + payload
    return bytes([0x10]) + _codificar_comprimento_restante(len(corpo)) + corpo


def _montar_publish(topico, payload, retain=False):
    """Monta um PUBLISH QoS0 direto em _buf_tx e devolve uma memoryview do
    trecho usado.

    Roda a cada publicação durante toda a vida do dispositivo: montar o
    pacote concatenando bytes (cabeçalho + tópico + payload) criava 4-5
    objetos intermediários por chamada. Aqui o único buffer é pré-alocado no
    import (quando o heap ainda está limpo) e reaproveitado. O resultado só
    é válido até a próxima chamada — seguro porque só loop_mqtt escreve no
    socket."""
    n_topico = len(topico)
    n_payload = len(payload)
    resto = 2 + n_topico + n_payload
    n_comprimento = 1 if resto < 128 else 2 if resto < 16384 else 3
    total = 1 + n_comprimento + resto
    buf = _buf_tx if total <= _TAM_BUF_TX else bytearray(total)

    buf[0] = 0x30 | (0x01 if retain else 0)
    i = 1
    while True:
        byte = resto & 0x7F
        resto >>= 7
        if resto:
            byte |= 0x80
        buf[i] = byte
        i += 1
        if not resto:
            break
    buf[i] = n_topico >> 8
    buf[i + 1] = n_topico & 0xFF
    i += 2
    buf[i:i + n_topico] = topico
    i += n_topico
    buf[i:i + n_payload] = payload
    return memoryview(buf)[:i + n_payload]


def _montar_subscribe(topicos, packet_id=1):
    """topicos: lista de tópicos — um único pacote SUBSCRIBE pode pedir
    inscrição em vários de uma vez (MQTT 3.1.1 permite múltiplos pares
    tópico/QoS por pacote)."""
    corpo = packet_id.to_bytes(2, "big")
    for topico in topicos:
        corpo += _codificar_string(topico) + bytes([0])
    return bytes([0x82]) + _codificar_comprimento_restante(len(corpo)) + corpo


def _decodificar_publish(corpo):
    """Extrai (tópico, payload) de um pacote PUBLISH QoS0 já sem o cabeçalho fixo."""
    comprimento_topico = int.from_bytes(corpo[0:2], "big")
    topico = bytes(corpo[2:2 + comprimento_topico]).decode()
    payload = bytes(corpo[2 + comprimento_topico:])
    return topico, payload


def _erro_de_memoria(e):
    if isinstance(e, MemoryError):
        return True
    if isinstance(e, OSError) and e.args and e.args[0] in _ERROS_MEMORIA:
        return True
    return "ALLOC" in str(e)


def _log_memoria(etapa):
    """RAM do heap do Python (gc) E do heap do ESP-IDF.

    O mbedTLS aloca o contexto TLS e os números grandes do RSA no heap do
    ESP-IDF, não no heap do gc — gc.mem_free() sozinho não mostra se o
    handshake tem memória. esp32.idf_heap_info() devolve, por região,
    (total, livre, maior bloco livre, mínimo livre já registrado): o "maior
    bloco" é o que decide se o handshake cabe."""
    idf = ""
    try:
        import esp32
        livre = 0
        maior = 0
        for regiao in esp32.idf_heap_info(esp32.HEAP_DATA):
            livre += regiao[1]
            if regiao[2] > maior:
                maior = regiao[2]
        idf = " | idf livre=%d maior_bloco=%d" % (livre, maior)
    except Exception:
        pass
    print("[MEM] %s: gc livre=%d usado=%d%s" % (etapa, gc.mem_free(), gc.mem_alloc(), idf))


# ==========================================
# I/O (depende de socket real — não testável fora do MicroPython)
# ==========================================
#
# settimeout() não é respeitado por escritas nesta build (confirmado em
# teste real: write() travou por mais de 40s numa conexão morta, mesmo com o
# timeout aplicado no socket bruto antes do wrap SSL). Por isso o socket
# fica não-bloqueante (setblocking(False), ver _conectar) e o prazo é
# controlado aqui. As esperas entre tentativas são `await` — nunca
# time.sleep — para que a automação (doses de pH, bomba, WDT) continue
# rodando enquanto o broker não responde.


async def _escrever(dados):
    limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
    vista = memoryview(dados)
    total = len(vista)
    enviados = 0
    while enviados < total:
        if time.ticks_diff(limite, time.ticks_ms()) < 0:
            raise OSError("Timeout ao escrever no socket MQTT")
        try:
            n = _sock.write(vista[enviados:])
        except OSError as e:
            if not e.args or e.args[0] not in _ERROS_TRANSITORIOS:
                raise
            n = None
        if n:
            enviados += n
        else:
            await asyncio.sleep_ms(50)


def _ler_disponivel(vista):
    """Uma leitura não-bloqueante: None se ainda não há dado, n > 0 bytes
    lidos. readinto() devolvendo 0 é fim de stream (broker/rede fechou a
    conexão) — antes isso era tratado como "sem dado" e o laço esperava o
    timeout inteiro antes de perceber a desconexão."""
    try:
        n = _sock.readinto(vista)
    except OSError as e:
        if not e.args or e.args[0] not in _ERROS_TRANSITORIOS:
            raise
        return None
    if n == 0:
        raise OSError("Conexão MQTT encerrada pelo broker")
    return n


async def _ler_em(buffer, limite):
    """Preenche `buffer` inteiro direto via readinto() (sem concatenar
    pedaços), até o prazo absoluto `limite` (ticks_ms) do pacote."""
    vista = memoryview(buffer)
    total = len(vista)
    lidos = 0
    while lidos < total:
        if time.ticks_diff(limite, time.ticks_ms()) < 0:
            raise OSError("Timeout ao ler do socket MQTT")
        n = _ler_disponivel(vista[lidos:])
        if n:
            lidos += n
        else:
            await asyncio.sleep_ms(50)


async def _ler_resto_pacote(primeiro_byte, limite):
    """Com o primeiro byte do cabeçalho fixo já lido, lê o comprimento
    restante e o corpo. Um único prazo vale para o pacote inteiro (antes
    cada pedaço tinha 10s próprios, somando 30s+ por pacote)."""
    global _ultimo_dado_recebido
    multiplicador = 1
    comprimento = 0
    while True:
        await _ler_em(_buf_cab, limite)
        comprimento += (_buf_cab[0] & 0x7F) * multiplicador
        if not _buf_cab[0] & 0x80:
            break
        multiplicador *= 128
    corpo = b""
    if comprimento:
        corpo = bytearray(comprimento)
        await _ler_em(corpo, limite)
    _ultimo_dado_recebido = time.time()
    return primeiro_byte >> 4, corpo


async def _ler_pacote():
    """Lê um pacote completo, esperando por ele (usado no handshake)."""
    limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
    await _ler_em(_buf_cab, limite)
    return await _ler_resto_pacote(_buf_cab[0], limite)


def _conexao_parece_viva():
    """Detecta uma conexão morta ANTES de arriscar um write() nela: PING é
    enviado a cada _INTERVALO_PING_S, então mais de _LIMITE_INATIVIDADE_S
    sem receber nada do broker (nem PINGRESP) indica broker/rede fora do ar."""
    if _sock is None:
        return False
    return (time.time() - _ultimo_dado_recebido) <= _LIMITE_INATIVIDADE_S


def _ao_receber_mensagem(topico, mensagem):
    """Despacha a mensagem recebida para a mesma lógica já usada pela
    automação — sem duplicar controle de hardware nem de configuração de
    cultivo.

    devices/{id}/config/setpoints e devices/{id}/config/modo_operacao são
    retidos pelo broker: chegam automaticamente ao (re)conectar/assinar,
    mesmo que o comando original tenha sido publicado enquanto o ESP32
    estava offline — é assim que a configuração da nuvem é sincronizada no
    boot, sem precisar de uma segunda sessão HTTPS (que essa placa não
    sustenta em paralelo ao MQTT).

    Import de sensors/storage é local (não no topo do módulo): mqtt_client é
    importado por main.py antes de app.server, e um import de sensors aqui
    carregaria drivers/ADC antes da primeira tentativa de conexão,
    reduzindo o bloco de RAM contígua disponível para o handshake TLS."""
    from app import sensors, storage

    try:
        dados = ujson.loads(mensagem)
    except ValueError:
        print(f"[MQTT] Payload inválido recebido em {topico}: {mensagem}")
        return

    try:
        if topico.endswith("/config/setpoints"):
            storage.atualizar_setpoints(
                dados.get("ph_min"), dados.get("ph_max"),
                dados.get("ce_alvo"), dados.get("intervalo_bomba"),
            )
            sensors.aplicar_configuracao()
        elif topico.endswith("/config/modo_operacao"):
            storage.alterar_modo_operacao(dados.get("modo"))
            sensors.aplicar_configuracao()
        else:
            tipo = dados.get("tipo")
            if tipo == "rele":
                sensors.acionar_rele(dados.get("rele"), dados.get("acao") == "ligar")
            elif tipo == "setpoints":
                storage.atualizar_setpoints(
                    dados.get("ph_min"), dados.get("ph_max"),
                    dados.get("ce_alvo"), dados.get("intervalo_bomba"),
                )
                sensors.aplicar_configuracao()
            elif tipo == "modo_operacao":
                storage.alterar_modo_operacao(dados.get("modo"))
                sensors.aplicar_configuracao()
            else:
                print(f"[MQTT] Tipo de comando desconhecido: {tipo}")
    except Exception as e:
        # Erro no processamento não deve derrubar a conexão MQTT, que
        # continua saudável — só a mensagem era inválida.
        print(f"[MQTT] Erro ao processar mensagem de {topico}: {e}")


def _fechar_socket():
    global _sock
    if _sock is not None:
        try:
            _sock.close()
        except Exception:
            pass
        _sock = None


async def _conectar():
    """Cliente MQTT mínimo escrito à mão (CONNECT/PUBLISH/SUBSCRIBE/PING),
    substituindo o umqtt.simple congelado no firmware.

    Motivo: o umqtt.simple não honra timeout em operações de rede já
    estabelecidas nesta build (confirmado em teste real — publish()/
    check_msg() travavam por mais de 40s numa conexão morta). A defesa
    real: o socket vira não-bloqueante logo após o handshake TLS, e
    _escrever()/_ler_em() controlam o prazo manualmente.

    DNS, connect() TCP e handshake TLS continuam bloqueantes (limitados pelo
    settimeout do socket bruto); por isso loop_mqtt nunca chama esta função
    durante uma dose de pH."""
    global _sock, _endereco, _ultimo_ping, _ultimo_dado_recebido

    if _endereco is None:
        _endereco = socket.getaddrinfo(device_config.MQTT_HOST, device_config.MQTT_PORT)[0][-1]
    sock_bruto = socket.socket()
    sock_bruto.settimeout(_TIMEOUT_MS // 1000)
    try:
        sock_bruto.connect(_endereco)
        sock = ssl.wrap_socket(sock_bruto, server_hostname=device_config.MQTT_HOST)
    except Exception:
        _endereco = None  # o IP do broker pode ter mudado: resolve de novo
        try:
            sock_bruto.close()
        except Exception:
            pass
        raise
    try:
        sock.setblocking(False)
    except Exception:
        sock_bruto.setblocking(False)
    _sock = sock

    try:
        await _escrever(_montar_connect(
            device_config.DEVICE_ID, device_config.DEVICE_SECRET,
            _T_STATUS, keepalive_s=_KEEPALIVE_S,
        ))
        tipo, corpo = await _ler_pacote()
        if tipo != 2:
            raise OSError(f"Esperado CONNACK, recebido tipo {tipo}")
        if corpo[1] != 0:
            raise OSError(f"CONNECT recusado pelo broker (código {corpo[1]})")

        await _escrever(_montar_publish(_T_STATUS, b"online", retain=True))
        await _escrever(_montar_subscribe([_T_COMANDO, _T_CONFIG_SETPOINTS, _T_CONFIG_MODO]))
        tipo, corpo = await _ler_pacote()
        if tipo != 9:
            raise OSError(f"Esperado SUBACK, recebido tipo {tipo}")
    except Exception:
        # Se o handshake falhar no meio do caminho, o socket/contexto TLS
        # parcialmente criado precisa ser fechado explicitamente — sem isso,
        # cada tentativa falha vaza memória, até a próxima tentativa não ter
        # memória contígua suficiente para o handshake RSA.
        _fechar_socket()
        raise

    print("[MQTT] Conectado e inscrito no tópico de comando.")
    _ultimo_ping = time.time()
    _ultimo_dado_recebido = _ultimo_ping


async def _verificar_mensagens():
    """Processa os pacotes que já chegaram, sem esperar por novos.

    Drena até alguns pacotes por chamada em vez de um só: ao (re)conectar, o
    SUBACK e as duas configs retidas chegam juntos e podem ficar no buffer
    interno do TLS já decifrados — um select() no socket bruto não os
    enxerga, e lendo um pacote por "socket pronto" eles só sairiam a cada
    novo PINGRESP. Ler direto com readinto() não-bloqueante pega os dois
    casos."""
    for _ in range(5):
        if not _ler_disponivel(_buf_cab):
            return
        limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
        tipo, corpo = await _ler_resto_pacote(_buf_cab[0], limite)
        if tipo == 3:  # PUBLISH
            topico, payload = _decodificar_publish(corpo)
            _ao_receber_mensagem(topico, payload)
        # outros tipos (ex: PINGRESP) não exigem ação


def publicar_telemetria(dados):
    """Agenda a leitura atual para publicação em devices/{DEVICE_ID}/telemetria.

    Não faz I/O: só guarda a leitura mais recente, e loop_mqtt — o único
    dono do socket — a publica quando houver conexão. Assim a máquina de
    estados dos sensores nunca espera pela rede, dois pacotes nunca são
    escritos intercalados no mesmo socket e, sem conexão, a memória usada
    fica limitada a uma única leitura (a mais nova substitui a anterior, que
    era descartada de qualquer jeito)."""
    global _telemetria_pendente
    _telemetria_pendente = dados


def publicar_estado(dados):
    """Agenda o estado (modo + relés) para publicação RETIDA em
    devices/{DEVICE_ID}/estado — retido para o backend receber o estado
    atual assim que (re)assinar, mesmo que a mudança tenha sido antes.
    Mesmo esquema de publicar_telemetria: sem I/O, só o mais recente."""
    global _estado_pendente
    _estado_pendente = dados


async def _publicar_estado_pendente():
    global _estado_pendente
    dados = _estado_pendente
    await _escrever(_montar_publish(_T_ESTADO, ujson.dumps(dados).encode(), retain=True))
    if _estado_pendente is dados:
        _estado_pendente = None


async def _publicar_telemetria_pendente():
    global _telemetria_pendente
    dados = _telemetria_pendente
    await _escrever(_montar_publish(_T_TELEMETRIA, ujson.dumps(dados).encode()))
    if _telemetria_pendente is dados:
        _telemetria_pendente = None
    print("[MQTT] Telemetria publicada.")


def conectar_inicial():
    """Tenta uma conexão MQTT o mais cedo possível no boot — antes de
    main.py importar app.server (que importa sensors/drivers). Esse é o
    único momento em que existe um bloco contíguo de RAM grande o bastante
    para o handshake TLS/RSA (visto em teste real: a mesma conexão que
    falha com heap fragmentado depois do boot completo funciona aqui).
    Falha aqui não é fatal — loop_mqtt() assume o backoff normal depois."""
    if device_config is None:
        return
    if not network.WLAN(network.STA_IF).isconnected():
        print("[MQTT] Sem Wi-Fi no boot — loop_mqtt() conectará quando a rede voltar.")
        return
    try:
        gc.collect()
        _log_memoria("antes de conectar (boot)")
        asyncio.run(_conectar())
        _log_memoria("conectado (boot)")
    except Exception as e:
        print(f"[MQTT] Conexão inicial falhou: {e}. loop_mqtt() tentará novamente.")


def _reiniciar_se_seguro(sensors, motivo):
    """Reboot deliberado como último recurso — nunca no meio de uma dose de
    pH ou de um ciclo da motobomba (nesse caso só registra e volta; a
    próxima falha tenta de novo)."""
    if sensors.dose_ph_em_andamento or sensors.rotina_bomba_andamento:
        print(f"[MQTT] Reboot adiado (atuador em ciclo temporizado): {motivo}")
        return
    print(f"[MQTT] Reiniciando a placa: {motivo}")
    sensors.desligar_atuadores()
    import machine
    time.sleep_ms(200)  # deixa o print sair pela serial
    machine.reset()


async def loop_mqtt():
    """Tarefa dedicada e única dona do socket MQTT: processa mensagens,
    envia PING e telemetria, e reconecta com backoff exponencial.

    Política de recuperação:
    - Wi-Fi fora: não tenta DNS/TLS (cada tentativa bloquearia o loop e
      falharia de qualquer jeito); pede reconexão do Wi-Fi a cada
      _INTERVALO_RECONECTAR_WIFI_S.
    - Broker inacessível/recusando: backoff de _BACKOFF_MIN_S até
      _BACKOFF_MAX_S, indefinidamente. Reiniciar não traz o broker de volta,
      então isso NÃO conta para reboot (antes, 8 falhas de qualquer tipo —
      ~4 min de broker ou roteador fora — reiniciavam a placa).
    - Falha de memória no handshake (ENOMEM, *_ALLOC_FAILED,
      MBEDTLS_ERR_RSA_PUBLIC_FAILED — confirmado em teste real como sintoma
      de heap fragmentado): só um boot devolve RAM contígua, então
      _FALHAS_MEMORIA_PARA_REBOOT seguidas reiniciam a placa.
    - Último recurso: _LIMITE_SEM_NUVEM_S sem broker por qualquer motivo
      reinicia (cobre um driver de Wi-Fi travado).
    Os reboots são sempre adiados enquanto houver dose/bomba em ciclo."""
    global _ultimo_ping, _estado_pendente
    if device_config is None:
        print("[MQTT] device_config não encontrado — recursos de nuvem desativados.")
        return
    from app import sensors
    # Estado inicial: a conexão do boot (conectar_inicial) aconteceu antes de
    # sensors existir, então ninguém publicou o estado ainda.
    _estado_pendente = sensors.estado_atual()
    wlan = network.WLAN(network.STA_IF)
    atraso_reconexao = _BACKOFF_MIN_S
    falhas_memoria = 0
    sem_nuvem_desde = None if _sock is not None else time.time()
    ultimo_pedido_wifi = time.time()
    ultimo_log_memoria = time.time()
    while True:
        try:
            agora = time.time()
            if _sock is None:
                if sem_nuvem_desde is not None and agora - sem_nuvem_desde > _LIMITE_SEM_NUVEM_S:
                    _reiniciar_se_seguro(sensors, f"sem broker há mais de {_LIMITE_SEM_NUVEM_S}s")
                if not wlan.isconnected():
                    if agora - ultimo_pedido_wifi >= _INTERVALO_RECONECTAR_WIFI_S:
                        print("[MQTT] Wi-Fi desconectado — solicitando reconexão.")
                        ultimo_pedido_wifi = agora
                        try:
                            wlan.connect()  # sem argumentos: reusa SSID/senha do boot
                        except Exception as e:
                            print(f"[MQTT] Falha ao pedir reconexão do Wi-Fi: {e}")
                    await asyncio.sleep(2)
                    continue
                if sensors.dose_ph_em_andamento:
                    # DNS/TCP/TLS ainda bloqueiam o loop por alguns segundos:
                    # não pode acontecer com uma bomba dosadora ligada.
                    await asyncio.sleep(1)
                    continue
                sensors.alimentar_wdt()
                gc.collect()
                _log_memoria("antes de conectar")
                await _conectar()
                _log_memoria("conectado")
                _estado_pendente = sensors.estado_atual()  # republica após reconectar
                atraso_reconexao = _BACKOFF_MIN_S
                falhas_memoria = 0
                sem_nuvem_desde = None
            elif not _conexao_parece_viva():
                raise OSError(f"Sem dados do broker há mais de {_LIMITE_INATIVIDADE_S}s")

            await _verificar_mensagens()
            if _estado_pendente is not None:
                await _publicar_estado_pendente()
            if _telemetria_pendente is not None:
                await _publicar_telemetria_pendente()
            if time.time() - _ultimo_ping >= _INTERVALO_PING_S:
                await _escrever(_PINGREQ)
                _ultimo_ping = time.time()
            if time.time() - ultimo_log_memoria >= _INTERVALO_LOG_MEMORIA_S:
                ultimo_log_memoria = time.time()
                _log_memoria("periódico")
            await asyncio.sleep_ms(300)
        except Exception as e:
            _fechar_socket()
            if sem_nuvem_desde is None:
                sem_nuvem_desde = time.time()
            if _erro_de_memoria(e):
                falhas_memoria += 1
            else:
                falhas_memoria = 0
            print(f"[MQTT] Erro de conexão: {e}. Nova tentativa em {atraso_reconexao}s "
                  f"(falhas de memória seguidas: {falhas_memoria}/{_FALHAS_MEMORIA_PARA_REBOOT}).")
            if falhas_memoria >= _FALHAS_MEMORIA_PARA_REBOOT:
                _reiniciar_se_seguro(sensors, "falhas de memória seguidas no handshake TLS")
            await asyncio.sleep(atraso_reconexao)
            atraso_reconexao = min(atraso_reconexao * 2, _BACKOFF_MAX_S)
