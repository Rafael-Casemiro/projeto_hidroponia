"""Conexões WebSocket abertas pelas placas (device_id → conexão).

Fica na memória do processo: funciona com um único processo uvicorn (o
Procfile atual). Escalar para várias instâncias exigiria um intermediário
entre elas (ex: Redis pub/sub)."""
import asyncio
import threading

from fastapi import WebSocket

_PRAZO_ENVIO_S = 5


class _Conexao:
    def __init__(self, websocket: WebSocket, loop: asyncio.AbstractEventLoop):
        self.websocket = websocket
        self.loop = loop
        # Comandos do painel (threadpool) e o pong do próprio laço de
        # recepção podem enviar ao mesmo tempo: um envio por vez.
        self._trava_envio = asyncio.Lock()

    async def enviar(self, mensagem: dict) -> None:
        async with self._trava_envio:
            await self.websocket.send_json(mensagem)


_conexoes: dict[str, _Conexao] = {}
_trava = threading.Lock()


def registrar(device_id: str, websocket: WebSocket) -> tuple[_Conexao, _Conexao | None]:
    """Registra a conexão nova e devolve (nova, anterior). Uma placa que
    reconecta antes de o servidor perceber a queda da conexão antiga fica
    com a nova; quem chama fecha a anterior."""
    conexao = _Conexao(websocket, asyncio.get_running_loop())
    with _trava:
        anterior = _conexoes.get(device_id)
        _conexoes[device_id] = conexao
    return conexao, anterior


def remover(device_id: str, conexao: _Conexao) -> bool:
    """Remove a conexão se ela ainda for a registrada. False quando já foi
    substituída por uma mais nova (a placa continua online)."""
    with _trava:
        if _conexoes.get(device_id) is not conexao:
            return False
        del _conexoes[device_id]
        return True


def conectado(device_id: str) -> bool:
    with _trava:
        return device_id in _conexoes


def enviar(device_id: str, mensagem: dict) -> bool:
    """Envia uma mensagem à placa a partir de código síncrono (endpoints REST
    rodam no threadpool). False se a placa não está conectada ou o envio
    falhou/demorou mais que _PRAZO_ENVIO_S."""
    with _trava:
        conexao = _conexoes.get(device_id)
    if conexao is None:
        return False
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        # Bloquear esperando o próprio event loop o travaria para sempre.
        raise RuntimeError("conexoes.enviar() é para código síncrono; no event loop use conexao.enviar()")
    futuro = asyncio.run_coroutine_threadsafe(conexao.enviar(mensagem), conexao.loop)
    try:
        futuro.result(timeout=_PRAZO_ENVIO_S)
        return True
    except Exception as e:
        futuro.cancel()
        print(f"[WS] Falha ao enviar para {device_id}: {e}")
        return False
