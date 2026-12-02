def _criar_usuario_e_obter_token(client, email="dono@example.com"):
    client.post("/api/auth/registrar", json={"email": email, "senha": "senha12345", "nome": "Dono"})
    resposta = client.post("/api/auth/login", json={"email": email, "senha": "senha12345"})
    return resposta.json()["access_token"]


def test_criar_device_retorna_id_e_secret(client):
    token = _criar_usuario_e_obter_token(client)
    resposta = client.post(
        "/api/devices",
        json={"apelido": "Estufa Principal"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["device_id"].startswith("dev_")
    assert len(corpo["device_secret"]) == 64
    assert corpo["apelido"] == "Estufa Principal"
    # host por onde o painel chegou: a placa usa o mesmo para o WebSocket
    assert corpo["servidor_host"] == "testserver"


def test_criar_device_sem_token_retorna_401(client):
    resposta = client.post("/api/devices", json={"apelido": "Sem Auth"})
    assert resposta.status_code == 401


def test_listar_devices_retorna_dispositivo_criado_como_admin(client):
    token = _criar_usuario_e_obter_token(client)
    client.post("/api/devices", json={"apelido": "Estufa A"}, headers={"Authorization": f"Bearer {token}"})
    resposta = client.get("/api/devices", headers={"Authorization": f"Bearer {token}"})
    assert resposta.status_code == 200
    dispositivos = resposta.json()
    assert len(dispositivos) == 1
    assert dispositivos[0]["nivel"] == "admin"
    assert dispositivos[0]["ultimo_visto_em"] is None


def test_comando_publica_e_registra_log(client, db_session):
    from app.main import app
    from app.deps import get_publicador_comando

    chamadas = []
    app.dependency_overrides[get_publicador_comando] = lambda: (
        lambda device_id, payload: chamadas.append((device_id, payload))
    )

    token = _criar_usuario_e_obter_token(client, email="cmd@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Cmd"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/comando",
        json={"rele": "motobomba", "acao": "ligar"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert resposta.status_code == 200
    assert chamadas == [(device_id, {"tipo": "rele", "rele": "motobomba", "acao": "ligar"})]

    from app.models import LogComando
    assert db_session.query(LogComando).filter_by(device_id=device_id).count() == 1


def test_comando_de_visualizador_retorna_403(client, db_session):
    from app.main import app
    from app.deps import get_publicador_comando
    from app.models import DeviceMember, User

    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)

    token_dono = _criar_usuario_e_obter_token(client, email="dono2@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa B"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta = client.post(
        f"/api/devices/{device_id}/comando",
        json={"rele": "motobomba", "acao": "ligar"},
        headers={"Authorization": f"Bearer {token_visualizador}"},
    )
    assert resposta.status_code == 403


def test_setpoints_publica_payload_correto(client, db_session):
    import json
    from app.main import app
    from app.deps import get_publicador_comando

    chamadas = []
    app.dependency_overrides[get_publicador_comando] = lambda: (
        lambda device_id, payload: chamadas.append((device_id, payload))
    )

    token = _criar_usuario_e_obter_token(client, email="setpoints@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa SP"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/setpoints",
        json={"ph_min": 5.5, "ph_max": 6.5, "ce_min": 1.2, "ce_max": 2.0, "intervalo_bomba": 15},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 200
    assert chamadas == [(device_id, {
        "tipo": "setpoints", "ph_min": 5.5, "ph_max": 6.5, "ce_min": 1.2, "ce_max": 2.0,
        "intervalo_bomba": 15, "ce_alvo": 2.0,
    })]

    from app.models import LogComando
    log = (
        db_session.query(LogComando)
        .filter_by(device_id=device_id, rele="setpoints")
        .first()
    )
    assert log is not None
    assert json.loads(log.acao) == {
        "tipo": "setpoints", "ph_min": 5.5, "ph_max": 6.5, "ce_min": 1.2, "ce_max": 2.0,
        "intervalo_bomba": 15, "ce_alvo": 2.0,
    }


def test_modo_operacao_publica_payload_correto(client):
    from app.main import app
    from app.deps import get_publicador_comando

    chamadas = []
    app.dependency_overrides[get_publicador_comando] = lambda: (
        lambda device_id, payload: chamadas.append((device_id, payload))
    )

    token = _criar_usuario_e_obter_token(client, email="modo-retido@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Modo Retido"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/modo_operacao",
        json={"modo": "AUTOMATICO"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 200
    assert chamadas == [(device_id, {"tipo": "modo_operacao", "modo": "AUTOMATICO"})]


def test_modo_operacao_invalido_retorna_400(client):
    from app.main import app
    from app.deps import get_publicador_comando
    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)

    token = _criar_usuario_e_obter_token(client, email="modo@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Modo"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/modo_operacao",
        json={"modo": "INVALIDO"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 400


def test_modo_operacao_de_visualizador_retorna_403(client, db_session):
    from app.main import app
    from app.deps import get_publicador_comando
    from app.models import DeviceMember, User
    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)

    token_dono = _criar_usuario_e_obter_token(client, email="dono4@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Modo2"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador2@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador2@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta = client.post(
        f"/api/devices/{device_id}/modo_operacao",
        json={"modo": "AUTOMATICO"},
        headers={"Authorization": f"Bearer {token_visualizador}"},
    )
    assert resposta.status_code == 403


def test_obter_configuracao_retorna_padrao_sem_historico(client):
    token = _criar_usuario_e_obter_token(client, email="config-padrao@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Config"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.get(
        f"/api/devices/{device_id}/configuracao",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 200
    assert resposta.json() == {
        "ph_min": 5.5, "ph_max": 6.5, "ce_min": 1.2, "ce_max": 2.0, "intervalo_bomba": 15,
        "modo_operacao": "MANUAL",
    }


def test_obter_configuracao_reflete_ultima_atualizacao(client):
    from app.main import app
    from app.deps import get_publicador_comando
    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)

    token = _criar_usuario_e_obter_token(client, email="config-atualizada@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Config 2"}, headers={"Authorization": f"Bearer {token}"}
    )
    device_id = device_resp.json()["device_id"]

    client.post(
        f"/api/devices/{device_id}/setpoints",
        json={"ph_min": 5.8, "ph_max": 6.2, "ce_min": 1.4, "ce_max": 1.8, "intervalo_bomba": 20},
        headers={"Authorization": f"Bearer {token}"},
    )
    client.post(
        f"/api/devices/{device_id}/modo_operacao",
        json={"modo": "AUTOMATICO"},
        headers={"Authorization": f"Bearer {token}"},
    )

    resposta = client.get(
        f"/api/devices/{device_id}/configuracao",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 200
    assert resposta.json() == {
        "ph_min": 5.8, "ph_max": 6.2, "ce_min": 1.4, "ce_max": 1.8, "intervalo_bomba": 20,
        "modo_operacao": "AUTOMATICO",
    }


def test_listar_membros_visivel_para_admin_e_visualizador(client, db_session):
    from app.models import DeviceMember, User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros5@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 5"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador-lista@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador-lista@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta_admin = client.get(
        f"/api/devices/{device_id}/membros", headers={"Authorization": f"Bearer {token_dono}"}
    )
    assert resposta_admin.status_code == 200
    assert len(resposta_admin.json()) == 2

    resposta_visualizador = client.get(
        f"/api/devices/{device_id}/membros", headers={"Authorization": f"Bearer {token_visualizador}"}
    )
    assert resposta_visualizador.status_code == 200
    assert len(resposta_visualizador.json()) == 2


def test_listar_membros_sem_acesso_retorna_403(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros5b@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 5b"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_estranho = _criar_usuario_e_obter_token(client, email="estranho@example.com")
    resposta = client.get(
        f"/api/devices/{device_id}/membros", headers={"Authorization": f"Bearer {token_estranho}"}
    )
    assert resposta.status_code == 403


def test_convidar_membro_com_conta_existente_cria_membership(client, db_session):
    from app.models import DeviceMember, User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros1@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 1"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    _criar_usuario_e_obter_token(client, email="visualizador-existente@example.com")

    resposta = client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "visualizador-existente@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["status"] == "membro_adicionado"
    assert corpo["membro"]["email"] == "visualizador-existente@example.com"
    assert corpo["membro"]["nivel"] == "visualizador"

    convidado = db_session.query(User).filter_by(email="visualizador-existente@example.com").first()
    membro = db_session.query(DeviceMember).filter_by(device_id=device_id, user_id=convidado.id).first()
    assert membro is not None


def test_convidar_membro_sem_conta_cria_convite_pendente(client, db_session):
    from app.models import DeviceInvite

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros2@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 2"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "sem-conta@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 201
    assert resposta.json() == {"status": "convite_pendente", "membro": None}
    assert db_session.query(DeviceInvite).filter_by(device_id=device_id, email="sem-conta@example.com").count() == 1


def test_convidar_membro_ja_existente_retorna_409(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros3@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 3"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    _criar_usuario_e_obter_token(client, email="ja-membro@example.com")
    client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "ja-membro@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )

    resposta = client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "ja-membro@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 409


def test_convidar_membro_convite_duplicado_retorna_409(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros3b@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 3b"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "convite-repetido@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    resposta = client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "convite-repetido@example.com"},
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 409


def test_convidar_membro_de_visualizador_retorna_403(client, db_session):
    from app.models import DeviceMember, User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros4@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 4"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador-membros@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador-membros@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta = client.post(
        f"/api/devices/{device_id}/membros",
        json={"email": "outra-pessoa@example.com"},
        headers={"Authorization": f"Bearer {token_visualizador}"},
    )
    assert resposta.status_code == 403


def test_remover_visualizador_funciona(client, db_session):
    from app.models import DeviceMember, User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros6@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 6"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador-remover@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador-remover@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta = client.delete(
        f"/api/devices/{device_id}/membros/{usuario_visualizador.id}",
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 200

    ainda_membro = (
        db_session.query(DeviceMember)
        .filter_by(device_id=device_id, user_id=usuario_visualizador.id)
        .first()
    )
    assert ainda_membro is None


def test_remover_admin_retorna_400(client, db_session):
    from app.models import User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros7@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 7"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]
    dono = db_session.query(User).filter_by(email="dono-membros7@example.com").first()

    resposta = client.delete(
        f"/api/devices/{device_id}/membros/{dono.id}",
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 400


def test_remover_membro_de_visualizador_retorna_403(client, db_session):
    from app.models import DeviceMember, User

    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros8@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 8"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    token_visualizador = _criar_usuario_e_obter_token(client, email="visualizador-remover2@example.com")
    usuario_visualizador = db_session.query(User).filter(User.email == "visualizador-remover2@example.com").first()
    db_session.add(DeviceMember(device_id=device_id, user_id=usuario_visualizador.id, nivel="visualizador"))
    db_session.commit()

    resposta = client.delete(
        f"/api/devices/{device_id}/membros/{usuario_visualizador.id}",
        headers={"Authorization": f"Bearer {token_visualizador}"},
    )
    assert resposta.status_code == 403


def test_remover_membro_inexistente_retorna_404(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono-membros9@example.com")
    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Membros 9"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    resposta = client.delete(
        f"/api/devices/{device_id}/membros/999999",
        headers={"Authorization": f"Bearer {token_dono}"},
    )
    assert resposta.status_code == 404


def test_setpoints_recusam_faixa_de_ce_invertida(client):
    from app.main import app
    from app.deps import get_publicador_comando
    app.dependency_overrides[get_publicador_comando] = lambda: (lambda *args: None)

    token = _criar_usuario_e_obter_token(client, email="ce-invertida@example.com")
    device_id = client.post(
        "/api/devices", json={"apelido": "Estufa CE"}, headers={"Authorization": f"Bearer {token}"}
    ).json()["device_id"]

    resposta = client.post(
        f"/api/devices/{device_id}/setpoints",
        json={"ph_min": 5.5, "ph_max": 6.5, "ce_min": 2.0, "ce_max": 1.5, "intervalo_bomba": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 422


def test_configuracao_converte_setpoints_antigos_com_ce_alvo(client, db_session):
    # Registros de antes da faixa de CE têm só ce_alvo: o painel mostrava 0 até ele.
    import json

    from app.models import LogComando, User

    token = _criar_usuario_e_obter_token(client, email="ce-antigo@example.com")
    device_id = client.post(
        "/api/devices", json={"apelido": "Estufa Antiga"}, headers={"Authorization": f"Bearer {token}"}
    ).json()["device_id"]
    usuario = db_session.query(User).filter_by(email="ce-antigo@example.com").first()
    db_session.add(LogComando(device_id=device_id, user_id=usuario.id, rele="setpoints", acao=json.dumps({
        "tipo": "setpoints", "ph_min": 6.0, "ph_max": 7.5, "ce_alvo": 2.5, "intervalo_bomba": 3,
    })))
    db_session.commit()

    resposta = client.get(
        f"/api/devices/{device_id}/configuracao", headers={"Authorization": f"Bearer {token}"}
    )
    assert resposta.status_code == 200
    assert resposta.json() == {
        "ph_min": 6.0, "ph_max": 7.5, "ce_min": 0.0, "ce_max": 2.5, "intervalo_bomba": 3,
        "modo_operacao": "MANUAL",
    }
