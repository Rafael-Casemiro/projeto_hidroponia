import json


def _criar_usuario_e_obter_token(client, email="estado@example.com"):
    client.post("/api/auth/registrar", json={"email": email, "senha": "senha12345", "nome": "Estado"})
    resposta = client.post("/api/auth/login", json={"email": email, "senha": "senha12345"})
    return resposta.json()["access_token"]


def _criar_device(client, token, apelido="Estufa Estado"):
    resposta = client.post("/api/devices", json={"apelido": apelido}, headers={"Authorization": f"Bearer {token}"})
    return resposta.json()["device_id"]


_RELES = {"motobomba": True, "valvula": False, "bomba_ph_up": False, "bomba_ph_down": False}


def test_estado_sem_mensagens_do_dispositivo_retorna_nulos(client):
    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)

    resposta = client.get(f"/api/devices/{device_id}/estado", headers={"Authorization": f"Bearer {token}"})

    assert resposta.status_code == 200
    assert resposta.json() == {"modo": None, "reles": None, "online": None, "atualizado_em": None}


def test_estado_reportado_aparece_na_api(client, db_session):
    from app.processamento import processar_estado

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)

    processar_estado(db_session, device_id, json.dumps({"modo": "AUTOMATICO", "reles": _RELES}).encode())

    corpo = client.get(f"/api/devices/{device_id}/estado", headers={"Authorization": f"Bearer {token}"}).json()
    assert corpo["modo"] == "AUTOMATICO"
    assert corpo["reles"] == _RELES
    assert corpo["atualizado_em"] is not None


def test_estado_mais_recente_substitui_o_anterior(client, db_session):
    from app.processamento import processar_estado

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)

    processar_estado(db_session, device_id, json.dumps({"modo": "AUTOMATICO", "reles": _RELES}).encode())
    desligados = {nome: False for nome in _RELES}
    processar_estado(db_session, device_id, json.dumps({"modo": "MANUAL", "reles": desligados}).encode())

    corpo = client.get(f"/api/devices/{device_id}/estado", headers={"Authorization": f"Bearer {token}"}).json()
    assert corpo["modo"] == "MANUAL"
    assert corpo["reles"] == desligados


def test_estado_com_payload_invalido_e_ignorado(client, db_session):
    from app.processamento import processar_estado

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)

    processar_estado(db_session, device_id, b"isto nao e json")
    processar_estado(db_session, device_id, json.dumps({"modo": "QUALQUER", "reles": _RELES}).encode())

    corpo = client.get(f"/api/devices/{device_id}/estado", headers={"Authorization": f"Bearer {token}"}).json()
    assert corpo["modo"] is None


def test_estado_de_device_desconhecido_e_ignorado(db_session):
    from app.models import DeviceEstado
    from app.processamento import processar_estado

    processar_estado(db_session, "dev_naoexiste", json.dumps({"modo": "MANUAL", "reles": _RELES}).encode())

    assert db_session.query(DeviceEstado).count() == 0


def test_status_online_offline_reportado(client, db_session):
    from app.processamento import processar_status

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)
    url = f"/api/devices/{device_id}/estado"
    cabecalho = {"Authorization": f"Bearer {token}"}

    processar_status(db_session, device_id, b"online")
    assert client.get(url, headers=cabecalho).json()["online"] is True

    processar_status(db_session, device_id, b"offline")
    assert client.get(url, headers=cabecalho).json()["online"] is False


def test_estado_sem_acesso_retorna_403(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-estado@example.com")
    device_id = _criar_device(client, token_dono)
    token_outro = _criar_usuario_e_obter_token(client, email="outro-estado@example.com")

    resposta = client.get(f"/api/devices/{device_id}/estado", headers={"Authorization": f"Bearer {token_outro}"})

    assert resposta.status_code == 403


def test_comando_em_modo_automatico_retorna_409_sem_publicar(client):
    from app.main import app
    from app.deps import get_publicador_comando

    chamadas = []
    app.dependency_overrides[get_publicador_comando] = lambda: (
        lambda device_id, payload: chamadas.append((device_id, payload))
    )

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)
    cabecalho = {"Authorization": f"Bearer {token}"}
    client.post(f"/api/devices/{device_id}/modo_operacao", json={"modo": "AUTOMATICO"}, headers=cabecalho)
    chamadas.clear()

    resposta = client.post(
        f"/api/devices/{device_id}/comando", json={"rele": "motobomba", "acao": "ligar"}, headers=cabecalho
    )

    assert resposta.status_code == 409
    assert chamadas == []


def test_comando_volta_a_funcionar_apos_mudar_para_manual(client):
    from app.main import app
    from app.deps import get_publicador_comando

    chamadas = []
    app.dependency_overrides[get_publicador_comando] = lambda: (
        lambda device_id, payload: chamadas.append((device_id, payload))
    )

    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)
    cabecalho = {"Authorization": f"Bearer {token}"}
    client.post(f"/api/devices/{device_id}/modo_operacao", json={"modo": "AUTOMATICO"}, headers=cabecalho)
    client.post(f"/api/devices/{device_id}/modo_operacao", json={"modo": "MANUAL"}, headers=cabecalho)
    chamadas.clear()

    resposta = client.post(
        f"/api/devices/{device_id}/comando", json={"rele": "motobomba", "acao": "ligar"}, headers=cabecalho
    )

    assert resposta.status_code == 200
    assert chamadas == [(device_id, {"tipo": "rele", "rele": "motobomba", "acao": "ligar"})]


def test_comando_com_rele_desconhecido_retorna_422(client):
    from app.main import app
    from app.deps import get_publicador_comando

    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)
    token = _criar_usuario_e_obter_token(client)
    device_id = _criar_device(client, token)

    resposta = client.post(
        f"/api/devices/{device_id}/comando",
        json={"rele": "aquecedor", "acao": "ligar"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert resposta.status_code == 422


def test_mudancas_de_rele_viram_eventos_no_historico(client, db_session):
    from app.processamento import processar_estado

    token = _criar_usuario_e_obter_token(client, email="eventos@example.com")
    device_id = _criar_device(client, token)
    desligados = {nome: False for nome in _RELES}

    # Primeiro estado: sem anterior para comparar, nenhum evento.
    processar_estado(db_session, device_id, {"modo": "AUTOMATICO", "reles": desligados})
    # A automação abre a válvula e depois fecha.
    processar_estado(db_session, device_id,
                     {"modo": "AUTOMATICO", "reles": {**desligados, "valvula": True}, "origem": "automacao"})
    processar_estado(db_session, device_id,
                     {"modo": "AUTOMATICO", "reles": desligados, "origem": "automacao"})
    # Estado repetido não gera evento.
    processar_estado(db_session, device_id, {"modo": "AUTOMATICO", "reles": desligados})

    resposta = client.get(f"/api/devices/{device_id}/eventos_reles", headers={"Authorization": f"Bearer {token}"})

    assert resposta.status_code == 200
    eventos = resposta.json()
    assert [(e["rele"], e["ligado"], e["origem"]) for e in eventos] == [
        ("valvula", False, "automacao"),
        ("valvula", True, "automacao"),
    ]
    assert all(e["modo"] == "AUTOMATICO" for e in eventos)


def test_estado_sem_origem_continua_aceito(client, db_session):
    from app.processamento import processar_estado

    token = _criar_usuario_e_obter_token(client, email="sem-origem@example.com")
    device_id = _criar_device(client, token)
    desligados = {nome: False for nome in _RELES}

    processar_estado(db_session, device_id, {"modo": "MANUAL", "reles": desligados})
    processar_estado(db_session, device_id, {"modo": "MANUAL", "reles": {**desligados, "motobomba": True}})

    eventos = client.get(f"/api/devices/{device_id}/eventos_reles",
                         headers={"Authorization": f"Bearer {token}"}).json()
    assert eventos == [{"timestamp": eventos[0]["timestamp"], "rele": "motobomba", "ligado": True,
                        "modo": "MANUAL", "origem": None}]


def test_eventos_reles_sem_acesso_retorna_403(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-eventos@example.com")
    device_id = _criar_device(client, token_dono)
    token_outro = _criar_usuario_e_obter_token(client, email="outro-eventos@example.com")

    resposta = client.get(f"/api/devices/{device_id}/eventos_reles",
                          headers={"Authorization": f"Bearer {token_outro}"})

    assert resposta.status_code == 403
