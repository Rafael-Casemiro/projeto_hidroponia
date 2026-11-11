import time

import pytest
from starlette.websockets import WebSocketDisconnect

_RELES = {"motobomba": True, "valvula": False, "bomba_ph_up": False, "bomba_ph_down": False}


def _criar_usuario_e_obter_token(client, email="ws@example.com"):
    client.post("/api/auth/registrar", json={"email": email, "senha": "senha12345", "nome": "WS"})
    resposta = client.post("/api/auth/login", json={"email": email, "senha": "senha12345"})
    return resposta.json()["access_token"]


def _criar_device(client, token):
    resposta = client.post("/api/devices", json={"apelido": "Estufa WS"}, headers={"Authorization": f"Bearer {token}"})
    corpo = resposta.json()
    return corpo["device_id"], corpo["device_secret"]


def _conectar(client, device_id, device_secret):
    return client.websocket_connect(
        "/ws/dispositivo", headers={"X-Device-Id": device_id, "X-Device-Secret": device_secret},
    )


def _sincronizar(ws):
    """O servidor trata as mensagens em ordem: quando o pong chega, tudo que
    foi enviado antes do ping já foi processado."""
    ws.send_json({"tipo": "ping"})
    assert ws.receive_json() == {"tipo": "pong"}


def _esperar_online(client, token, device_id, esperado):
    # A marcação de offline roda depois que o cliente já fechou a conexão.
    url = f"/api/devices/{device_id}/estado"
    for _ in range(50):
        if client.get(url, headers={"Authorization": f"Bearer {token}"}).json()["online"] is esperado:
            return
        time.sleep(0.05)
    pytest.fail(f"online não chegou a {esperado}")


@pytest.fixture()
def mqtt_falso(monkeypatch):
    """Registra o que cairia no fallback MQTT, sem tocar em broker real."""
    chamadas = []
    monkeypatch.setattr("app.deps._publicar_comando_mqtt", lambda device_id, payload: chamadas.append((device_id, payload)))
    return chamadas


@pytest.mark.parametrize("cabecalhos", [
    {"X-Device-Id": "CERTO", "X-Device-Secret": "0" * 64},
    {"X-Device-Id": "dev_naoexiste", "X-Device-Secret": "SECRET"},
    {},
])
def test_conexao_com_credenciais_invalidas_e_recusada(client, cabecalhos):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)
    cabecalhos = {k: (device_id if v == "CERTO" else device_secret if v == "SECRET" else v) for k, v in cabecalhos.items()}

    with pytest.raises(WebSocketDisconnect) as erro:
        with client.websocket_connect("/ws/dispositivo", headers=cabecalhos):
            pass
    assert erro.value.code == 1008


def test_sem_configuracao_registrada_a_placa_so_recebe_pong(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    with _conectar(client, device_id, device_secret) as ws:
        _sincronizar(ws)  # nenhuma mensagem de configuração antes do pong


def test_configuracao_do_painel_e_enviada_ao_conectar(client, mqtt_falso):
    from app.main import app
    from app.deps import get_publicador_configuracao_modo, get_publicador_configuracao_setpoints

    app.dependency_overrides[get_publicador_configuracao_setpoints] = lambda: (lambda *args: None)
    app.dependency_overrides[get_publicador_configuracao_modo] = lambda: (lambda *args: None)
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)
    cabecalho = {"Authorization": f"Bearer {token}"}
    client.post(f"/api/devices/{device_id}/setpoints",
                json={"ph_min": 5.8, "ph_max": 6.2, "ce_alvo": 1.8, "intervalo_bomba": 20}, headers=cabecalho)
    client.post(f"/api/devices/{device_id}/modo_operacao", json={"modo": "AUTOMATICO"}, headers=cabecalho)

    with _conectar(client, device_id, device_secret) as ws:
        assert ws.receive_json() == {
            "tipo": "setpoints", "ph_min": 5.8, "ph_max": 6.2, "ce_alvo": 1.8, "intervalo_bomba": 20,
        }
        assert ws.receive_json() == {"tipo": "modo_operacao", "modo": "AUTOMATICO"}


def test_telemetria_e_estado_recebidos_sao_gravados(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)
    cabecalho = {"Authorization": f"Bearer {token}"}

    with _conectar(client, device_id, device_secret) as ws:
        ws.send_json({"tipo": "telemetria", "ph": 6.1, "ce": 1.9, "tds": 950.0, "temperatura": 24.5, "nivel": "CHEIO"})
        ws.send_json({"tipo": "estado", "modo": "MANUAL", "reles": _RELES})
        ws.send_text("isto não é json")  # ignorada, não derruba a conexão
        _sincronizar(ws)

    leituras = client.get(f"/api/devices/{device_id}/leituras", headers=cabecalho).json()
    assert len(leituras) == 1 and leituras[0]["ph"] == 6.1 and leituras[0]["nivel"] == "CHEIO"
    estado = client.get(f"/api/devices/{device_id}/estado", headers=cabecalho).json()
    assert estado["modo"] == "MANUAL" and estado["reles"] == _RELES


def test_online_enquanto_conectado_e_offline_ao_desconectar(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    with _conectar(client, device_id, device_secret) as ws:
        _sincronizar(ws)
        _esperar_online(client, token, device_id, True)
    _esperar_online(client, token, device_id, False)


def test_comando_vai_pelo_websocket_quando_a_placa_esta_conectada(client, mqtt_falso):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    with _conectar(client, device_id, device_secret) as ws:
        _sincronizar(ws)
        resposta = client.post(
            f"/api/devices/{device_id}/comando",
            json={"rele": "valvula", "acao": "ligar"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resposta.status_code == 200
        assert ws.receive_json() == {"tipo": "rele", "rele": "valvula", "acao": "ligar"}
    assert mqtt_falso == []


def test_comando_cai_no_mqtt_quando_a_placa_nao_esta_no_websocket(client, mqtt_falso):
    token = _criar_usuario_e_obter_token(client)
    device_id, _ = _criar_device(client, token)

    resposta = client.post(
        f"/api/devices/{device_id}/comando",
        json={"rele": "valvula", "acao": "ligar"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert resposta.status_code == 200
    assert mqtt_falso == [(device_id, {"tipo": "rele", "rele": "valvula", "acao": "ligar"})]


def test_nova_conexao_da_mesma_placa_substitui_a_anterior(client, mqtt_falso):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    with _conectar(client, device_id, device_secret) as antiga:
        _sincronizar(antiga)
        with _conectar(client, device_id, device_secret) as nova:
            _sincronizar(nova)
            with pytest.raises(WebSocketDisconnect):
                antiga.receive_json()  # o servidor fechou a antiga

            client.post(
                f"/api/devices/{device_id}/comando",
                json={"rele": "motobomba", "acao": "desligar"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert nova.receive_json() == {"tipo": "rele", "rele": "motobomba", "acao": "desligar"}
            # o fim da conexão antiga não pode marcar a placa como offline
            _esperar_online(client, token, device_id, True)
