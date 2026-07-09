import asyncio
import gc
import select
import socket
import ssl
import time
import ujson

try:
    import device_config
except ImportError:
    device_config = None

_sock = None
_ultimo_ping = 0
_ultimo_dado_recebido = 0
_TIMEOUT_S = 10
_LIMITE_INATIVIDADE_S = 60

_reserva = None
_TAMANHO_RESERVA = 120 * 1024


def _liberar_reserva():
    """Libera o bloco de RAM reservado (ver _realocar_reserva) bem antes do
    handshake TLS/RSA de uma reconexão. Na primeira conexão (chamada via
    conectar_inicial, antes de qualquer reserva existir) é um no-op."""
    global _reserva
    if _reserva is not None:
        _reserva = None
        gc.collect()


def _realocar_reserva():
    """Reserva de novo um bloco contíguo de RAM (nunca fragmentado, porque
    fica alocado sem uso) para a PRÓXIMA reconexão.

    Motivo: depois do boot inicial, sensors/drivers já carregados
    fragmentam o heap de um jeito que o MicroPython nunca desfaz sozinho
    (não há compactador de memória nessa VM) — confirmado em teste real,
    reconexões falhavam com MBEDTLS_ERR_RSA_PUBLIC_FAILED mesmo com ~96KB
    "livres" (soma de vários pedaços pequenos, nenhum grande o bastante).
    Este bloco, alocado de uma vez e nunca dividido, garante pelo menos
    _TAMANHO_RESERVA bytes contíguos quando liberado — do tamanho que se
    provou suficiente para o handshake RSA logo no boot."""
    global _reserva
    try:
        _reserva = bytearray(_TAMANHO_RESERVA)
    except MemoryError:
        _reserva = None
        print("[MQTT] Não foi possível reservar RAM para a próxima reconexão.")

# ==========================================
# CODIFICAÇÃO/DECODIFICAÇÃO DE PACOTES MQTT 3.1.1
# (funções puras — sem I/O — testadas isoladamente antes de ir para o
# hardware; ver scratchpad/teste_encoding_mqtt.py)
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
    primeiro_byte = 0x30 | (0x01 if retain else 0)
    corpo = _codificar_string(topico) + payload
    return bytes([primeiro_byte]) + _codificar_comprimento_restante(len(corpo)) + corpo


def _montar_subscribe(topicos, packet_id=1):
    """topicos: lista de tópicos — um único pacote SUBSCRIBE pode pedir
    inscrição em vários de uma vez (MQTT 3.1.1 permite múltiplos pares
    tópico/QoS por pacote)."""
    corpo = packet_id.to_bytes(2, "big")
    for topico in topicos:
        corpo += _codificar_string(topico) + bytes([0])
    return bytes([0x82]) + _codificar_comprimento_restante(len(corpo)) + corpo


def _montar_pingreq():
    return bytes([0xC0, 0x00])


def _decodificar_publish(corpo):
    """Extrai (tópico, payload) de um pacote PUBLISH QoS0 já sem o cabeçalho fixo."""
    comprimento_topico = int.from_bytes(corpo[0:2], "big")
    topico = corpo[2:2 + comprimento_topico].decode()
    payload = corpo[2 + comprimento_topico:]
    return topico, payload


# ==========================================
# I/O (depende de socket real — não testável fora do MicroPython)
# ==========================================


def _escrever(dados):
    """Escreve todos os bytes, com prazo real de _TIMEOUT_S segundos.

    settimeout() não é respeitado nesta build (confirmado em teste real,
    mesmo aplicado no socket bruto antes do wrap SSL — write() travou por
    mais de 40s numa conexão morta de qualquer jeito). Por isso o socket
    fica em modo não-bloqueante de verdade (setblocking(False), ver
    _conectar) e o prazo é controlado aqui manualmente: cada tentativa que
    falhar (conexão realmente morta ou apenas buffer cheio no momento —
    não dá pra distinguir com certeza nesta API) espera um pouco e tenta de
    novo, até estourar o prazo — nunca trava para sempre."""
    limite = time.time() + _TIMEOUT_S
    enviados = 0
    ultimo_erro = None
    while enviados < len(dados):
        if time.time() > limite:
            raise ultimo_erro or OSError("Timeout ao escrever no socket MQTT")
        try:
            n = _sock.write(dados[enviados:])
        except OSError as e:
            ultimo_erro = e
            n = None
        if n:
            enviados += n
        else:
            time.sleep_ms(200)


def _ler_exato(n):
    """Lê exatamente n bytes do socket, com prazo real de _TIMEOUT_S segundos
    (mesmo raciocínio de _escrever — ver docstring lá)."""
    limite = time.time() + _TIMEOUT_S
    dados = b""
    ultimo_erro = None
    while len(dados) < n:
        if time.time() > limite:
            raise ultimo_erro or OSError("Timeout ao ler do socket MQTT")
        try:
            pedaco = _sock.read(n - len(dados))
        except OSError as e:
            ultimo_erro = e
            pedaco = None
        if pedaco:
            dados += pedaco
        else:
            time.sleep_ms(200)
    return dados


def _ler_comprimento_restante():
    multiplicador = 1
    valor = 0
    while True:
        byte = _ler_exato(1)[0]
        valor += (byte & 0x7F) * multiplicador
        if (byte & 0x80) == 0:
            break
        multiplicador *= 128
    return valor


def _ler_pacote():
    """Lê um pacote completo (cabeçalho fixo + corpo) e devolve (tipo, corpo).

    Atualiza _ultimo_dado_recebido — é o único ponto por onde qualquer dado
    do broker passa (CONNACK, SUBACK, PUBLISH, PINGRESP), então serve de
    sinal de vida da conexão para _conexao_parece_viva()."""
    global _ultimo_dado_recebido
    tipo = _ler_exato(1)[0] >> 4
    comprimento = _ler_comprimento_restante()
    corpo = _ler_exato(comprimento) if comprimento else b""
    _ultimo_dado_recebido = time.time()
    return tipo, corpo


def _conexao_parece_viva():
    """Detecta uma conexão morta ANTES de arriscar um write() nela.

    Necessário porque settimeout() não é respeitado por escritas nesta
    build, mesmo aplicado no socket bruto antes do wrap SSL (confirmado em
    teste real: travou por mais de 40s mesmo assim). Em vez de tentar
    limitar a escrita, evitamos fazê-la numa conexão que já não dá sinal de
    vida há tempo demais: enviamos PING a cada 15s, então mais de
    _LIMITE_INATIVIDADE_S sem receber nada (nem PINGRESP) indica broker/rede
    fora do ar."""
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
        elif topico.endswith("/config/modo_operacao"):
            storage.alterar_modo_operacao(dados.get("modo"))
        else:
            tipo = dados.get("tipo")
            if tipo == "rele":
                sensors.acionar_rele(dados.get("rele"), dados.get("acao") == "ligar")
            elif tipo == "setpoints":
                storage.atualizar_setpoints(
                    dados.get("ph_min"), dados.get("ph_max"),
                    dados.get("ce_alvo"), dados.get("intervalo_bomba"),
                )
            elif tipo == "modo_operacao":
                storage.alterar_modo_operacao(dados.get("modo"))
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


def _conectar():
    """Cliente MQTT mínimo escrito à mão (CONNECT/PUBLISH/SUBSCRIBE/PING),
    substituindo o umqtt.simple congelado no firmware.

    Motivo: o umqtt.simple não honra timeout em operações de rede já
    estabelecidas nesta build (confirmado em teste real — publish()/
    check_msg() travavam por mais de 40s numa conexão morta, sem lançar
    exceção, até o watchdog abortar). settimeout() também não resolve
    (testado tanto depois quanto antes do wrap SSL — write() travou do
    mesmo jeito). A defesa real: o socket vira não-bloqueante de verdade
    logo após o handshake TLS, e _escrever()/_ler_exato() controlam o
    prazo manualmente (ver suas docstrings)."""
    global _sock, _ultimo_ping

    _liberar_reserva()
    print(f"[MQTT] RAM livre após liberar reserva: {gc.mem_free()} bytes")

    topico_status = f"devices/{device_config.DEVICE_ID}/status"
    topico_comando = f"devices/{device_config.DEVICE_ID}/comando"
    topico_config_setpoints = f"devices/{device_config.DEVICE_ID}/config/setpoints"
    topico_config_modo = f"devices/{device_config.DEVICE_ID}/config/modo_operacao"

    endereco = socket.getaddrinfo(device_config.MQTT_HOST, device_config.MQTT_PORT)[0][-1]
    sock_bruto = socket.socket()
    sock_bruto.settimeout(_TIMEOUT_S)
    try:
        sock_bruto.connect(endereco)
        sock = ssl.wrap_socket(sock_bruto, server_hostname=device_config.MQTT_HOST)
    except Exception:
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
        _escrever(_montar_connect(
            device_config.DEVICE_ID, device_config.DEVICE_SECRET,
            topico_status, keepalive_s=30,
        ))
        tipo, corpo = _ler_pacote()
        if tipo != 2:
            raise OSError(f"Esperado CONNACK, recebido tipo {tipo}")
        if corpo[1] != 0:
            raise OSError(f"CONNECT recusado pelo broker (código {corpo[1]})")

        _escrever(_montar_publish(topico_status, b"online", retain=True))
        _escrever(_montar_subscribe([topico_comando, topico_config_setpoints, topico_config_modo]))
        tipo, corpo = _ler_pacote()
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
    gc.collect()
    _realocar_reserva()


def _verificar_mensagens():
    """Equivalente ao check_msg() do umqtt: só lê se já houver dado
    disponível no socket (select com timeout 0 — não bloqueia)."""
    prontos, _, _ = select.select([_sock], [], [], 0)
    if not prontos:
        return
    tipo, corpo = _ler_pacote()
    if tipo == 3:  # PUBLISH
        topico, payload = _decodificar_publish(corpo)
        _ao_receber_mensagem(topico, payload)
    # outros tipos (ex: PINGRESP) não exigem ação


def publicar_telemetria(dados):
    """Publica a leitura atual em devices/{DEVICE_ID}/telemetria, reaproveitando
    a conexão MQTT já aberta — evita o handshake TLS independente que uma
    requisição HTTPS exigiria. Esta placa não tem RAM contígua suficiente
    para duas sessões TLS simultâneas (confirmado em teste real: ENOMEM ao
    tentar HTTPS com o MQTT conectado). Best-effort: sem conexão, não
    publica e tenta de novo no próximo ciclo.

    Checa _conexao_parece_viva() antes de escrever: nunca arrisca um
    write() numa conexão já sem sinal de vida há tempo demais (ver
    _conexao_parece_viva)."""
    if not _conexao_parece_viva():
        print("[MQTT] Telemetria não publicada: sem conexão no momento.")
        _fechar_socket()
        return
    from app import sensors
    sensors.alimentar_wdt()
    topico = f"devices/{device_config.DEVICE_ID}/telemetria"
    try:
        _escrever(_montar_publish(topico, ujson.dumps(dados).encode()))
        print(f"[MQTT] Telemetria publicada em {topico}.")
    except Exception as e:
        print(f"[MQTT] Falha ao publicar telemetria: {e}")
        _fechar_socket()


def conectar_inicial():
    """Tenta uma conexão MQTT síncrona o mais cedo possível no boot — antes de
    main.py importar app.server (que importa sensors/drivers). Esse é o
    único momento em que existe um bloco contíguo de RAM grande o bastante
    para o handshake TLS/RSA (visto em teste real: a mesma conexão que
    falha com heap fragmentado depois do boot completo funciona aqui).
    Falha aqui não é fatal — loop_mqtt() assume o backoff normal depois."""
    if device_config is None:
        return
    try:
        gc.collect()
        print(f"[MQTT] RAM livre antes de conectar (boot): {gc.mem_free()} bytes")
        _conectar()
    except Exception as e:
        print(f"[MQTT] Conexão inicial falhou: {e}. loop_mqtt() tentará novamente.")


_FALHAS_RECONEXAO_PARA_REBOOT = 8


async def loop_mqtt():
    """Tarefa dedicada: verifica mensagens MQTT em intervalo curto (quase
    instantâneo) e reconecta com backoff exponencial em caso de falha.

    settimeout() não é respeitado por escritas nesta build (confirmado em
    teste real, mesmo aplicado no socket bruto antes do wrap SSL), então a
    defesa real é _conexao_parece_viva(): detecta a ausência de qualquer
    dado do broker (nem PINGRESP) por tempo demais e força reconexão antes
    de arriscar um write() que poderia travar o loop (e a automação junto)
    até o watchdog abortar.

    Depois de _FALHAS_RECONEXAO_PARA_REBOOT tentativas seguidas sem
    sucesso, força um reboot limpo (machine.reset()) em vez de continuar
    tentando: o heap fica fragmentado depois de um tempo rodando (Microdot
    não existe mais, mas sensores/drivers já carregados fragmentam o
    bastante para o handshake RSA falhar — confirmado em teste real,
    MBEDTLS_ERR_RSA_PUBLIC_FAILED em reconexões, mesmo com o write-hang já
    corrigido), e só um boot novo devolve RAM contígua suficiente. Isso é
    um reboot deliberado e registrado — diferente do abort do watchdog que
    tentamos eliminar."""
    global _ultimo_ping
    if device_config is None:
        print("[MQTT] device_config não encontrado — recursos de nuvem desativados.")
        return
    import machine
    from app import sensors
    atraso_reconexao = 2
    falhas_seguidas = 0
    intervalo_ping = 15  # segundos — bem menor que o keepalive de 30s
    while True:
        try:
            if _sock is None:
                sensors.alimentar_wdt()
                gc.collect()
                print(f"[MQTT] RAM livre antes de conectar: {gc.mem_free()} bytes")
                _conectar()
                atraso_reconexao = 2
                falhas_seguidas = 0
            elif not _conexao_parece_viva():
                print(f"[MQTT] Sem dados do broker há mais de {_LIMITE_INATIVIDADE_S}s — reconectando.")
                raise OSError("Conexão considerada morta (sem atividade do broker)")
            sensors.alimentar_wdt()
            _verificar_mensagens()
            if time.time() - _ultimo_ping >= intervalo_ping:
                _escrever(_montar_pingreq())
                _ultimo_ping = time.time()
            await asyncio.sleep_ms(300)
        except Exception as e:
            falhas_seguidas += 1
            print(f"[MQTT] Erro de conexão: {e}. Tentando novamente em {atraso_reconexao}s "
                  f"(falha {falhas_seguidas}/{_FALHAS_RECONEXAO_PARA_REBOOT})...")
            _fechar_socket()
            if falhas_seguidas >= _FALHAS_RECONEXAO_PARA_REBOOT:
                print("[MQTT] Muitas falhas de reconexão seguidas — reiniciando a placa para liberar RAM.")
                machine.reset()
            await asyncio.sleep(atraso_reconexao)
            atraso_reconexao = min(atraso_reconexao * 2, 60)
