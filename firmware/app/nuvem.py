import asyncio
import binascii
import gc
import hashlib
import network
import os
import socket
import ssl
import time
import ujson

try:
    import device_config
except ImportError:
    device_config = None

try:
    import secrets as _credenciais_wifi
except ImportError:
    _credenciais_wifi = None

_sock = None
_sock_bruto = None  # socket TCP por baixo do TLS, fechado junto com ele
_endereco = None  # resultado do getaddrinfo reaproveitado entre reconexões
_ultimo_ping = 0
_ultimo_dado_recebido = 0
_telemetria_pendente = None
_estado_pendente = None
# Leituras feitas sem servidor: (time.ticks_ms() da leitura, dados), da mais
# antiga para a mais nova. Enviadas ao reconectar, com o atraso de cada uma.
_fila_offline = []
_etapa = "-"  # última etapa de _conectar(), para o log de falhas

_TIMEOUT_MS = 10000          # prazo para ler/escrever UMA mensagem inteira
_INTERVALO_PING_S = 30       # o backend encerra a conexão após 90s sem mensagens
_LIMITE_INATIVIDADE_S = 75   # ~2 pongs perdidos + margem
_BACKOFF_MIN_S = 5
_BACKOFF_MAX_S = 300
_FALHAS_MEMORIA_PARA_REBOOT = 3
# Falhas seguidas ao conectar com o Wi-Fi conectado: reinicia só a interface
# Wi-Fi. Visto em teste real (01/12/2026): depois de uma queda do roteador, o
# Wi-Fi voltava, mas DNS/conexão falhavam sempre (OSError 16 e -202) até o
# reinício de 1 h; reiniciar a interface resolve sem perder a fila offline.
_FALHAS_PARA_REINICIAR_WIFI = 3
# Maior bloco livre do heap do ESP-IDF abaixo do qual o handshake TLS não
# cabe. Visto em teste real (01/12/2026): conexões que caem junto com a rede
# não devolvem ~30 KB do heap do ESP-IDF; com o maior bloco em 23 KB todo
# handshake falhava (OSError 16 na etapa TLS), e no boot ele fica em ~57-61 KB.
# Abaixo disto a placa guarda a fila offline na flash e reinicia na hora.
_MIN_BLOCO_TLS = 40000
_ARQUIVO_FILA = "/data/fila_offline.json"
_LIMITE_SEM_NUVEM_S = 3600   # último recurso: 1h sem servidor (Wi-Fi ou backend)
_INTERVALO_RECONECTAR_WIFI_S = 60
_INTERVALO_LOG_MEMORIA_S = 300
# Leituras guardadas sem servidor: ~1 h de telemetria (uma a cada ~80 s),
# que é o tempo até o reinício de último recurso. Acima disso, descarta as
# mais antigas. Cada leitura ocupa poucas centenas de bytes.
_MAX_FILA_OFFLINE = 50

# Erros que o próprio socket usa para dizer "agora não, tente de novo":
# EAGAIN, ETIMEDOUT, EINPROGRESS e MBEDTLS_ERR_SSL_WANT_READ/WANT_WRITE.
_ERROS_TRANSITORIOS = (11, 110, 115, -0x6900, -0x6880)

# Falhas de alocação (ENOMEM e *_ALLOC_FAILED do mbedTLS) e
# MBEDTLS_ERR_RSA_PUBLIC_FAILED, que nesta placa já foi observado como
# sintoma de falta de RAM contígua no handshake (ver loop_nuvem).
_ERROS_MEMORIA = (12, -0x7F00, -0x0010, -0x4280, -0x2880, -0x3F80, -0x4D80, -0x6180)

_CAMINHO_WS = "/ws/dispositivo"
_GUID_WS = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # fixo do RFC 6455
_TAM_MAX_RESPOSTA_HANDSHAKE = 1024
_TAM_MAX_QUADRO_RX = 1024    # o backend só envia JSON pequeno
_PING = b'{"tipo":"ping"}'

# Opcodes de quadro WebSocket (RFC 6455)
_OP_TEXTO = 0x1
_OP_CLOSE = 0x8
_OP_PING = 0x9
_OP_PONG = 0xA

_TAM_BUF_TX = 256
_buf_tx = bytearray(_TAM_BUF_TX)  # quadro montado aqui, sem concatenar bytes
_buf_byte = bytearray(1)          # leitura do handshake e de cabeçalho byte a byte
_buf_ext = bytearray(2)           # comprimento estendido de 16 bits


# ==========================================
# CODIFICAÇÃO DO PROTOCOLO WEBSOCKET (RFC 6455)
# (funções puras — sem I/O — testáveis fora do hardware)
# ==========================================


def _montar_handshake(host, chave, device_id, device_secret):
    """Pedido de upgrade HTTP → WebSocket. A placa se autentica pelos
    cabeçalhos X-Device-Id/X-Device-Secret, conferidos pelo backend antes de
    aceitar a conexão."""
    return (
        "GET " + _CAMINHO_WS + " HTTP/1.1\r\n"
        "Host: " + host + "\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: " + chave + "\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "X-Device-Id: " + device_id + "\r\n"
        "X-Device-Secret: " + device_secret + "\r\n"
        "\r\n"
    ).encode()


def _aceite_esperado(chave):
    """Sec-WebSocket-Accept que um servidor WebSocket de verdade devolve
    para esta chave: base64(SHA-1(chave + GUID))."""
    digest = hashlib.sha1(chave.encode() + _GUID_WS).digest()
    return _base64(digest)


def _base64(dados):
    # strip(): b2a_base64 termina com "\n" (sem depender disso em toda build)
    return binascii.b2a_base64(dados).decode().strip()


def _validar_resposta_handshake(resposta, chave):
    """Confere a resposta do upgrade (bytes); lança OSError com o motivo se
    não for um 101 com o Sec-WebSocket-Accept correto (ex: 403 = credenciais
    da placa recusadas pelo backend)."""
    texto = resposta.decode()
    linha_status = texto[:texto.find("\r\n")]
    if not linha_status.startswith("HTTP/1.1 101"):
        raise OSError("Handshake recusado pelo servidor: " + linha_status)
    campo = "\r\nsec-websocket-accept:"
    i = texto.lower().find(campo)
    if i < 0:
        raise OSError("Handshake sem Sec-WebSocket-Accept")
    i += len(campo)
    if texto[i:texto.find("\r\n", i)].strip() != _aceite_esperado(chave):
        raise OSError("Sec-WebSocket-Accept inválido")


def _montar_quadro(opcode, payload, mascara):
    """Monta um quadro final (FIN) da placa em _buf_tx e devolve uma
    memoryview do trecho usado. Quadros enviados por cliente são sempre
    mascarados (RFC 6455, 5.3) com os 4 bytes de `mascara`.

    Pré-alocado pelo mesmo motivo do antigo PUBLISH MQTT: roda a cada
    mensagem durante toda a vida do dispositivo. O resultado só é válido até
    a próxima chamada — seguro porque só loop_nuvem escreve no socket."""
    n = len(payload)
    if n > 0xFFFF:
        raise ValueError("Mensagem grande demais para um quadro")
    cabecalho = 2 if n < 126 else 4
    total = cabecalho + 4 + n
    buf = _buf_tx if total <= _TAM_BUF_TX else bytearray(total)

    buf[0] = 0x80 | opcode
    if n < 126:
        buf[1] = 0x80 | n
    else:
        buf[1] = 0x80 | 126
        buf[2] = n >> 8
        buf[3] = n & 0xFF
    buf[cabecalho:cabecalho + 4] = mascara
    i = cabecalho + 4
    for j in range(n):
        buf[i + j] = payload[j] ^ mascara[j & 3]
    return memoryview(buf)[:total]


def _maior_bloco_idf():
    """Maior bloco livre do heap do ESP-IDF (onde o mbedTLS aloca o TLS), ou
    None se não der para medir."""
    try:
        import esp32
        return max(regiao[2] for regiao in esp32.idf_heap_info(esp32.HEAP_DATA))
    except Exception:
        return None


def _erro_de_memoria(e):
    if isinstance(e, MemoryError):
        return True
    if _etapa == "TLS" and isinstance(e, OSError) and e.args and e.args[0] == 16:
        return True  # handshake sem memória contígua (visto em teste real)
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
# rodando enquanto o servidor não responde.


async def _escrever(dados):
    limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
    vista = memoryview(dados)
    total = len(vista)
    enviados = 0
    while enviados < total:
        if time.ticks_diff(limite, time.ticks_ms()) < 0:
            raise OSError("Timeout ao escrever no socket")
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


async def _enviar(opcode, payload):
    await _escrever(_montar_quadro(opcode, payload, os.urandom(4)))


def _ler_disponivel(vista):
    """Uma leitura não-bloqueante: None se ainda não há dado, n > 0 bytes
    lidos. readinto() devolvendo 0 é fim de stream (servidor/rede fechou a
    conexão)."""
    try:
        n = _sock.readinto(vista)
    except OSError as e:
        if not e.args or e.args[0] not in _ERROS_TRANSITORIOS:
            raise
        return None
    if n == 0:
        raise OSError("Conexão encerrada pelo servidor")
    return n


async def _ler_em(buffer, limite):
    """Preenche `buffer` inteiro direto via readinto() (sem concatenar
    pedaços), até o prazo absoluto `limite` (ticks_ms) da mensagem."""
    vista = memoryview(buffer)
    total = len(vista)
    lidos = 0
    while lidos < total:
        if time.ticks_diff(limite, time.ticks_ms()) < 0:
            raise OSError("Timeout ao ler do socket")
        n = _ler_disponivel(vista[lidos:])
        if n:
            lidos += n
        else:
            await asyncio.sleep_ms(50)


async def _ler_resto_quadro(primeiro_byte, limite):
    """Com o primeiro byte do quadro já lido, lê o comprimento e o corpo.
    Um único prazo vale para o quadro inteiro. Devolve (opcode, corpo).

    Quadros fragmentados, mascarados, de comprimento 64 bits ou maiores que
    _TAM_MAX_QUADRO_RX são erro de protocolo: o backend nunca os envia, e
    aceitá-los abriria espaço para alocações grandes no heap."""
    global _ultimo_dado_recebido
    if not primeiro_byte & 0x80:
        raise OSError("Quadro WebSocket fragmentado não suportado")
    await _ler_em(_buf_byte, limite)
    segundo_byte = _buf_byte[0]
    if segundo_byte & 0x80:
        raise OSError("Quadro do servidor não pode ser mascarado")
    comprimento = segundo_byte & 0x7F
    if comprimento == 126:
        await _ler_em(_buf_ext, limite)
        comprimento = (_buf_ext[0] << 8) | _buf_ext[1]
    elif comprimento == 127:
        raise OSError("Quadro WebSocket grande demais")
    if comprimento > _TAM_MAX_QUADRO_RX:
        raise OSError("Quadro WebSocket grande demais (%d bytes)" % comprimento)
    corpo = b""
    if comprimento:
        corpo = bytearray(comprimento)
        await _ler_em(corpo, limite)
    _ultimo_dado_recebido = time.time()
    return primeiro_byte & 0x0F, corpo


async def _ler_resposta_handshake():
    """Lê a resposta HTTP do upgrade byte a byte até a linha em branco —
    byte a byte para não consumir os quadros que o backend envia logo em
    seguida (a configuração), que podem chegar no mesmo registro TLS."""
    limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
    resposta = bytearray(_TAM_MAX_RESPOSTA_HANDSHAKE)
    n = 0
    while True:
        if n >= _TAM_MAX_RESPOSTA_HANDSHAKE:
            raise OSError("Resposta do handshake grande demais")
        await _ler_em(_buf_byte, limite)
        resposta[n] = _buf_byte[0]
        n += 1
        # fim dos cabeçalhos: \r\n\r\n (comparado byte a byte — bytearray do
        # MicroPython não tem endswith)
        if (n >= 4 and resposta[n - 1] == 10 and resposta[n - 2] == 13
                and resposta[n - 3] == 10 and resposta[n - 4] == 13):
            return bytes(resposta[:n])


def _conexao_parece_viva():
    """Detecta uma conexão morta ANTES de arriscar um write() nela: "ping" é
    enviado a cada _INTERVALO_PING_S, então mais de _LIMITE_INATIVIDADE_S
    sem receber nada do servidor (nem "pong") indica servidor/rede fora do
    ar."""
    if _sock is None:
        return False
    return (time.time() - _ultimo_dado_recebido) <= _LIMITE_INATIVIDADE_S


def _ao_receber_mensagem(mensagem):
    """Despacha a mensagem recebida para a mesma lógica já usada pela
    automação — sem duplicar controle de hardware nem de configuração de
    cultivo.

    Logo após cada (re)conexão o backend envia os setpoints e o modo que o
    painel configurou, mesmo que a mudança tenha sido feita com a placa
    offline — é assim que a configuração da nuvem é sincronizada.

    Import de sensors/storage é local (não no topo do módulo): nuvem é
    importado por main.py antes de app.server, e um import de sensors aqui
    carregaria drivers/ADC antes da primeira tentativa de conexão,
    reduzindo o bloco de RAM contígua disponível para o handshake TLS."""
    from app import sensors, storage

    try:
        dados = ujson.loads(mensagem)
        tipo = dados.get("tipo")
    except (ValueError, AttributeError):
        print(f"[NUVEM] Mensagem inválida recebida: {mensagem}")
        return

    try:
        if tipo == "pong":
            return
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
            print(f"[NUVEM] Tipo de mensagem desconhecido: {tipo}")
    except Exception as e:
        # Erro no processamento não deve derrubar a conexão, que continua
        # saudável — só a mensagem era inválida.
        print(f"[NUVEM] Erro ao processar mensagem do tipo {tipo}: {e}")


def _fechar_socket():
    """Fecha o TLS e o socket TCP por baixo dele (com a rede caída, o close
    do TLS pode falhar no meio e deixar o TCP aberto, prendendo memória)."""
    global _sock, _sock_bruto
    for s in (_sock, _sock_bruto):
        if s is not None:
            try:
                s.close()
            except Exception:
                pass
    _sock = None
    _sock_bruto = None
    gc.collect()


async def _conectar():
    """Abre a conexão WebSocket segura (wss) com o backend, escrita à mão
    sobre o socket TLS.

    Por que não um cliente pronto: nesta build, operações de rede já
    estabelecidas não honram timeout (confirmado em teste real com o antigo
    cliente MQTT — escritas travavam por mais de 40s numa conexão morta). A
    defesa real: o socket vira não-bloqueante logo após o handshake TLS, e
    _escrever()/_ler_em() controlam o prazo manualmente.

    DNS, connect() TCP e handshake TLS continuam bloqueantes (limitados pelo
    settimeout do socket bruto); por isso loop_nuvem nunca chama esta função
    durante uma dose de pH."""
    global _sock, _sock_bruto, _endereco, _ultimo_ping, _ultimo_dado_recebido, _etapa

    host = device_config.SERVIDOR_HOST
    if _endereco is None:
        _etapa = "DNS"
        _endereco = socket.getaddrinfo(host, device_config.SERVIDOR_PORTA)[0][-1]
    _etapa = "socket"
    sock_bruto = socket.socket()
    _sock_bruto = sock_bruto
    sock_bruto.settimeout(_TIMEOUT_MS // 1000)
    try:
        _etapa = "TCP"
        sock_bruto.connect(_endereco)
        _etapa = "TLS"
        sock = ssl.wrap_socket(sock_bruto, server_hostname=host)
    except Exception:
        _endereco = None  # o IP do servidor pode ter mudado: resolve de novo
        try:
            sock_bruto.close()
        except Exception:
            pass
        _sock_bruto = None
        raise
    try:
        sock.setblocking(False)
    except Exception:
        sock_bruto.setblocking(False)
    _sock = sock

    _etapa = "handshake WebSocket"
    try:
        chave = _base64(os.urandom(16))
        await _escrever(_montar_handshake(
            host, chave, device_config.DEVICE_ID, device_config.DEVICE_SECRET,
        ))
        _validar_resposta_handshake(await _ler_resposta_handshake(), chave)
    except Exception:
        # Se o handshake falhar no meio do caminho, o socket/contexto TLS
        # parcialmente criado precisa ser fechado explicitamente — sem isso,
        # cada tentativa falha vaza memória, até a próxima tentativa não ter
        # memória contígua suficiente para o handshake RSA.
        _fechar_socket()
        raise

    _etapa = "conectado"
    print("[NUVEM] Conectado ao servidor.")
    _ultimo_ping = time.time()
    _ultimo_dado_recebido = _ultimo_ping


async def _verificar_mensagens():
    """Processa os quadros que já chegaram, sem esperar por novos.

    Drena até alguns quadros por chamada: ao (re)conectar, a configuração
    chega em duas mensagens seguidas e pode ficar no buffer interno do TLS
    já decifrada — ler direto com readinto() não-bloqueante a enxerga, um
    select() no socket bruto não."""
    for _ in range(5):
        if not _ler_disponivel(_buf_byte):
            return
        limite = time.ticks_add(time.ticks_ms(), _TIMEOUT_MS)
        opcode, corpo = await _ler_resto_quadro(_buf_byte[0], limite)
        if opcode == _OP_TEXTO:
            _ao_receber_mensagem(bytes(corpo).decode())
        elif opcode == _OP_PING:
            await _enviar(_OP_PONG, corpo)
        elif opcode == _OP_CLOSE:
            raise OSError("Conexão encerrada pelo servidor (close)")
        elif opcode != _OP_PONG:
            raise OSError("Opcode WebSocket inesperado: %d" % opcode)


def publicar_telemetria(dados):
    """Agenda a leitura atual para envio ao backend.

    Não faz I/O: loop_nuvem — o único dono do socket — envia quando houver
    conexão. Assim a máquina de estados dos sensores nunca espera pela rede
    e duas mensagens nunca são escritas intercaladas no mesmo socket.

    Conectado: guarda só a leitura mais recente (a mais nova substitui a
    anterior). Sem servidor: guarda cada leitura na fila offline, com o
    instante em que foi feita, até _MAX_FILA_OFFLINE; ao reconectar, todas
    são enviadas com o atraso, e o backend grava cada uma no horário certo."""
    global _telemetria_pendente
    if _sock is None:
        _fila_offline.append((time.ticks_ms(), dados))
        if len(_fila_offline) > _MAX_FILA_OFFLINE:
            _fila_offline.pop(0)
        return
    _telemetria_pendente = dados


def publicar_estado(dados):
    """Agenda o estado (modo + relés) para envio ao backend. Mesmo esquema
    de publicar_telemetria: sem I/O, só o mais recente. Também é reenviado
    a cada reconexão (ver loop_nuvem)."""
    global _estado_pendente
    _estado_pendente = dados


async def _enviar_json(tipo, dados):
    """`dados` é o dict montado por sensors a cada chamada: recebe o campo
    "tipo" no próprio objeto, sem cópia."""
    dados["tipo"] = tipo
    await _enviar(_OP_TEXTO, ujson.dumps(dados).encode())


async def _enviar_estado_pendente():
    global _estado_pendente
    dados = _estado_pendente
    await _enviar_json("estado", dados)
    if _estado_pendente is dados:
        _estado_pendente = None


async def _enviar_leitura_da_fila():
    """Envia a leitura mais antiga da fila offline, com "atraso_s" (há
    quantos segundos foi feita). Só sai da fila depois de enviada."""
    momento, dados = _fila_offline[0]
    dados["atraso_s"] = max(0, time.ticks_diff(time.ticks_ms(), momento) // 1000)
    await _enviar_json("telemetria", dados)
    _fila_offline.pop(0)
    print("[NUVEM] Leitura guardada enviada (feita há %d s); restam %d."
          % (dados["atraso_s"], len(_fila_offline)))


async def _enviar_telemetria_pendente():
    global _telemetria_pendente
    dados = _telemetria_pendente
    await _enviar_json("telemetria", dados)
    if _telemetria_pendente is dados:
        _telemetria_pendente = None
    print("[NUVEM] Telemetria enviada.")


def _configurado():
    if device_config is None:
        print("[NUVEM] device_config não encontrado — recursos de nuvem desativados.")
        return False
    if not hasattr(device_config, "SERVIDOR_HOST"):
        print("[NUVEM] device_config sem SERVIDOR_HOST (arquivo da versão MQTT?) — "
              "copie de novo o arquivo mostrado no cadastro da placa.")
        return False
    return True


def conectar_inicial():
    """Tenta conectar o mais cedo possível no boot — antes de main.py
    importar app.server (que importa sensors/drivers). Esse é o único
    momento em que existe um bloco contíguo de RAM grande o bastante para o
    handshake TLS/RSA (visto em teste real: a mesma conexão que falha com
    heap fragmentado depois do boot completo funciona aqui). Falha aqui não
    é fatal — loop_nuvem() assume o backoff normal depois."""
    if not _configurado():
        return
    if not network.WLAN(network.STA_IF).isconnected():
        print("[NUVEM] Sem Wi-Fi no boot — loop_nuvem() conectará quando a rede voltar.")
        return
    try:
        gc.collect()
        _log_memoria("antes de conectar (boot)")
        asyncio.run(_conectar())
        _log_memoria("conectado (boot)")
    except Exception as e:
        print(f"[NUVEM] Conexão inicial falhou: {e}. loop_nuvem() tentará novamente.")


async def _reiniciar_wifi(wlan):
    """Desliga e religa a interface Wi-Fi e reconecta à rede do secrets.py:
    limpa um estado preso da pilha de rede sem reiniciar a placa (a fila de
    leituras offline e a automação continuam)."""
    global _endereco
    print("[NUVEM] Reiniciando a interface Wi-Fi...")
    _endereco = None
    try:
        wlan.disconnect()
    except Exception:
        pass
    wlan.active(False)
    await asyncio.sleep(1)
    wlan.active(True)
    try:
        wlan.config(txpower=8.5)  # mesma potência do boot.py (evita brown-out)
    except Exception:
        pass
    if _credenciais_wifi is not None:
        wlan.connect(_credenciais_wifi.WIFI_SSID, _credenciais_wifi.WIFI_PASS)
    else:
        wlan.connect()
    for _ in range(15):  # até 15 s pela associação, sem travar o event loop
        if wlan.isconnected():
            break
        await asyncio.sleep(1)
    print("[NUVEM] Wi-Fi reiniciado: %s" % ("conectado " + wlan.ifconfig()[0]
                                            if wlan.isconnected() else "ainda sem conexão"))


def _salvar_fila():
    """Grava a fila offline na flash antes de um reinício deliberado, com a
    idade de cada leitura (o relógio de ticks recomeça do zero no boot)."""
    if not _fila_offline:
        return
    try:
        agora = time.ticks_ms()
        itens = [[time.ticks_diff(agora, momento), dados] for momento, dados in _fila_offline]
        with open(_ARQUIVO_FILA, "w") as f:
            ujson.dump(itens, f)
        print("[NUVEM] %d leituras guardadas na flash antes do reinício." % len(itens))
    except Exception as e:
        print(f"[NUVEM] Falha ao guardar a fila na flash: {e}")


def _carregar_fila():
    """Recupera a fila gravada por _salvar_fila() e apaga o arquivo. A idade
    de cada leitura soma o tempo desde o boot (ticks começam perto de zero)
    e ~1 s do próprio reset."""
    try:
        with open(_ARQUIVO_FILA) as f:
            itens = ujson.load(f)
    except Exception:
        return
    try:
        os.remove(_ARQUIVO_FILA)
    except Exception:
        pass
    agora = time.ticks_ms()
    for idade_ms, dados in itens[-_MAX_FILA_OFFLINE:]:
        momento = time.ticks_add(agora, -(idade_ms + agora + 1000))
        _fila_offline.append((momento, dados))
    print("[NUVEM] %d leituras recuperadas da flash." % len(itens))


def _reiniciar_se_seguro(sensors, motivo):
    """Reboot deliberado como último recurso — nunca no meio de uma dose de
    pH ou de um ciclo da motobomba (nesse caso só registra e volta; a
    próxima falha tenta de novo)."""
    if sensors.dose_ph_em_andamento or sensors.rotina_bomba_andamento:
        print(f"[NUVEM] Reboot adiado (atuador em ciclo temporizado): {motivo}")
        return
    print(f"[NUVEM] Reiniciando a placa: {motivo}")
    sensors.desligar_atuadores()
    _salvar_fila()
    import machine
    time.sleep_ms(200)  # deixa o print sair pela serial
    machine.reset()


async def loop_nuvem():
    """Tarefa dedicada e única dona do socket: processa mensagens do
    backend, envia ping, estado e telemetria, e reconecta com backoff
    exponencial.

    Política de recuperação:
    - Wi-Fi fora: não tenta DNS/TLS (cada tentativa bloquearia o loop e
      falharia de qualquer jeito); pede reconexão do Wi-Fi a cada
      _INTERVALO_RECONECTAR_WIFI_S.
    - Servidor inacessível/recusando: backoff de _BACKOFF_MIN_S até
      _BACKOFF_MAX_S, indefinidamente. Reiniciar não traz o servidor de
      volta, então isso NÃO conta para reboot.
    - Falha de memória no handshake (ENOMEM, *_ALLOC_FAILED,
      MBEDTLS_ERR_RSA_PUBLIC_FAILED — confirmado em teste real como sintoma
      de heap fragmentado): só um boot devolve RAM contígua, então
      _FALHAS_MEMORIA_PARA_REBOOT seguidas reiniciam a placa.
    - Último recurso: _LIMITE_SEM_NUVEM_S sem servidor por qualquer motivo
      reinicia (cobre um driver de Wi-Fi travado).
    Os reboots são sempre adiados enquanto houver dose/bomba em ciclo."""
    global _ultimo_ping, _estado_pendente
    if not _configurado():
        return
    from app import sensors
    _carregar_fila()
    # Estado inicial: a conexão do boot (conectar_inicial) aconteceu antes de
    # sensors existir, então ninguém enviou o estado ainda.
    _estado_pendente = sensors.estado_atual()
    wlan = network.WLAN(network.STA_IF)
    atraso_reconexao = _BACKOFF_MIN_S
    falhas_memoria = 0
    falhas_seguidas = 0       # falhas de conexão com o Wi-Fi conectado
    wifi_estava_fora = False
    sem_nuvem_desde = None if _sock is not None else time.time()
    ultimo_pedido_wifi = time.time()
    ultimo_log_memoria = time.time()
    while True:
        try:
            agora = time.time()
            if _sock is None:
                if sem_nuvem_desde is not None and agora - sem_nuvem_desde > _LIMITE_SEM_NUVEM_S:
                    _reiniciar_se_seguro(sensors, f"sem servidor há mais de {_LIMITE_SEM_NUVEM_S}s")
                if not wlan.isconnected():
                    wifi_estava_fora = True
                    if agora - ultimo_pedido_wifi >= _INTERVALO_RECONECTAR_WIFI_S:
                        print("[NUVEM] Wi-Fi desconectado — solicitando reconexão.")
                        ultimo_pedido_wifi = agora
                        try:
                            wlan.connect()  # sem argumentos: reusa SSID/senha do boot
                        except Exception as e:
                            print(f"[NUVEM] Falha ao pedir reconexão do Wi-Fi: {e}")
                    await asyncio.sleep(2)
                    continue
                if wifi_estava_fora:
                    # Rede de volta: recomeça do intervalo mínimo em vez de
                    # herdar o backoff que cresceu durante a queda.
                    wifi_estava_fora = False
                    atraso_reconexao = _BACKOFF_MIN_S
                    falhas_seguidas = 0
                    print("[NUVEM] Wi-Fi de volta (IP %s)." % wlan.ifconfig()[0])
                if falhas_seguidas >= _FALHAS_PARA_REINICIAR_WIFI:
                    falhas_seguidas = 0
                    atraso_reconexao = _BACKOFF_MIN_S
                    await _reiniciar_wifi(wlan)
                    continue
                if sensors.dose_ph_em_andamento:
                    # DNS/TCP/TLS ainda bloqueiam o loop por alguns segundos:
                    # não pode acontecer com uma bomba dosadora ligada.
                    await asyncio.sleep(1)
                    continue
                sensors.alimentar_wdt()
                gc.collect()
                maior_bloco = _maior_bloco_idf()
                if maior_bloco is not None and maior_bloco < _MIN_BLOCO_TLS:
                    _log_memoria("sem memória para o TLS")
                    _reiniciar_se_seguro(sensors, f"maior bloco livre do ESP-IDF ({maior_bloco} B) "
                                                  f"abaixo do necessário para o TLS")
                    await asyncio.sleep(10)  # reinício adiado: tenta de novo em seguida
                    continue
                _log_memoria("antes de conectar")
                await _conectar()
                _log_memoria("conectado")
                _estado_pendente = sensors.estado_atual()  # reenvia após reconectar
                atraso_reconexao = _BACKOFF_MIN_S
                falhas_memoria = 0
                falhas_seguidas = 0
                sem_nuvem_desde = None
            elif not _conexao_parece_viva():
                raise OSError(f"Sem dados do servidor há mais de {_LIMITE_INATIVIDADE_S}s")

            await _verificar_mensagens()
            if _estado_pendente is not None:
                await _enviar_estado_pendente()
            if _fila_offline:
                await _enviar_leitura_da_fila()  # uma por volta do laço
            if _telemetria_pendente is not None:
                await _enviar_telemetria_pendente()
            if time.time() - _ultimo_ping >= _INTERVALO_PING_S:
                await _enviar(_OP_TEXTO, _PING)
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
                if wlan.isconnected():
                    falhas_seguidas += 1
            try:
                ip = wlan.ifconfig()[0] if wlan.isconnected() else "sem Wi-Fi"
            except Exception:
                ip = "?"
            print(f"[NUVEM] Erro de conexão: {e} (etapa: {_etapa}, IP: {ip}). "
                  f"Nova tentativa em {atraso_reconexao}s "
                  f"(falhas de memória seguidas: {falhas_memoria}/{_FALHAS_MEMORIA_PARA_REBOOT}; "
                  f"falhas com Wi-Fi: {falhas_seguidas}/{_FALHAS_PARA_REINICIAR_WIFI}).")
            if falhas_memoria >= _FALHAS_MEMORIA_PARA_REBOOT:
                _reiniciar_se_seguro(sensors, "falhas de memória seguidas no handshake TLS")
            await asyncio.sleep(atraso_reconexao)
            atraso_reconexao = min(atraso_reconexao * 2, _BACKOFF_MAX_S)
