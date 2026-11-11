import asyncio
import json

from fastapi import APIRouter, Depends, Header, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app import conexoes, processamento
from app.database import get_db
from app.models import Device
from app.security import verificar_device_secret

router = APIRouter(tags=["dispositivo"])

# A placa manda "ping" a cada 30s (e telemetria a cada 60s): 90s sem nada
# significa conexão morta mesmo que o TCP ainda não tenha percebido.
_LIMITE_INATIVIDADE_S = 90


def _autenticar(db: Session, device_id: str | None, device_secret: str | None) -> bool:
    if not device_id or not device_secret:
        return False
    device = db.get(Device, device_id)
    return device is not None and verificar_device_secret(device_secret, device.device_secret_hash)


@router.websocket("/ws/dispositivo")
async def conexao_dispositivo(
    websocket: WebSocket,
    x_device_id: str | None = Header(default=None),
    x_device_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Canal persistente da placa: ela envia telemetria/estado/ping, e o
    backend envia a configuração ao conectar e os comandos do painel.

    As operações de banco são síncronas e rodam no threadpool para não
    travar o event loop, que atende também o painel."""
    if not await run_in_threadpool(_autenticar, db, x_device_id, x_device_secret):
        # Fechar antes do accept recusa o handshake (HTTP 403 para a placa).
        await websocket.close(code=1008)
        return
    device_id = x_device_id

    await websocket.accept()
    conexao, anterior = conexoes.registrar(device_id, websocket)
    if anterior is not None:
        print(f"[WS] {device_id} reconectou; fechando a conexão anterior.")
        try:
            await anterior.websocket.close(code=1000)
        except Exception:
            pass
    print(f"[WS] {device_id} conectado.")

    try:
        await run_in_threadpool(processamento.marcar_online, db, device_id, True)
        for mensagem in await run_in_threadpool(processamento.mensagens_de_configuracao, db, device_id):
            await conexao.enviar(mensagem)

        while True:
            texto = await asyncio.wait_for(websocket.receive_text(), timeout=_LIMITE_INATIVIDADE_S)
            try:
                dados = json.loads(texto)
                tipo = dados.get("tipo")
            except (ValueError, AttributeError):
                print(f"[WS] Mensagem inválida de {device_id}: {texto[:100]!r}")
                continue
            if tipo == "ping":
                await conexao.enviar({"tipo": "pong"})
            elif tipo == "telemetria":
                await run_in_threadpool(processamento.processar_telemetria, db, device_id, dados)
            elif tipo == "estado":
                await run_in_threadpool(processamento.processar_estado, db, device_id, dados)
            else:
                print(f"[WS] Tipo de mensagem desconhecido de {device_id}: {tipo!r}")
    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        print(f"[WS] {device_id} sem mensagens há {_LIMITE_INATIVIDADE_S}s; encerrando.")
        try:
            await websocket.close(code=1001)
        except Exception:
            pass
    except Exception as e:
        print(f"[WS] Erro na conexão de {device_id}: {e}")
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if conexoes.remover(device_id, conexao):
            print(f"[WS] {device_id} desconectado.")
            try:
                await run_in_threadpool(processamento.marcar_online, db, device_id, False)
            except Exception as e:
                print(f"[WS] Falha ao marcar {device_id} offline: {e}")
