def test_registrar_cria_usuario(client):
    resposta = client.post("/api/auth/registrar", json={
        "email": "usuario@example.com", "senha": "senha12345", "nome": "Usuário Teste",
    })
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["email"] == "usuario@example.com"
    assert "senha" not in corpo
    assert "senha_hash" not in corpo


def test_registrar_rejeita_email_duplicado(client):
    payload = {"email": "dup@example.com", "senha": "senha12345", "nome": "Dup"}
    client.post("/api/auth/registrar", json=payload)
    resposta = client.post("/api/auth/registrar", json=payload)
    assert resposta.status_code == 409


def test_login_com_credenciais_corretas_retorna_token(client):
    client.post("/api/auth/registrar", json={
        "email": "login@example.com", "senha": "senha12345", "nome": "Login Teste",
    })
    resposta = client.post("/api/auth/login", json={"email": "login@example.com", "senha": "senha12345"})
    assert resposta.status_code == 200
    assert "access_token" in resposta.json()


def test_login_com_senha_errada_retorna_401(client):
    client.post("/api/auth/registrar", json={
        "email": "errado@example.com", "senha": "senha12345", "nome": "Errado",
    })
    resposta = client.post("/api/auth/login", json={"email": "errado@example.com", "senha": "senha-errada"})
    assert resposta.status_code == 401


def test_me_retorna_dados_do_usuario_logado(client):
    client.post("/api/auth/registrar", json={
        "email": "me@example.com", "senha": "senha12345", "nome": "Perfil Teste",
    })
    login = client.post("/api/auth/login", json={"email": "me@example.com", "senha": "senha12345"})
    token = login.json()["access_token"]

    resposta = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["email"] == "me@example.com"
    assert corpo["nome"] == "Perfil Teste"
    assert "senha" not in corpo
    assert "senha_hash" not in corpo


def test_me_sem_token_retorna_401(client):
    resposta = client.get("/api/auth/me")
    assert resposta.status_code == 401


def test_registrar_materializa_convite_pendente_do_email(client, db_session):
    from app.models import DeviceInvite, DeviceMember, User

    client.post("/api/auth/registrar", json={
        "email": "dono-convite@example.com", "senha": "senha12345", "nome": "Dono Convite",
    })
    login = client.post("/api/auth/login", json={"email": "dono-convite@example.com", "senha": "senha12345"})
    token_dono = login.json()["access_token"]

    device_resp = client.post(
        "/api/devices", json={"apelido": "Estufa Convite"}, headers={"Authorization": f"Bearer {token_dono}"}
    )
    device_id = device_resp.json()["device_id"]

    db_session.add(DeviceInvite(device_id=device_id, email="convidado@example.com"))
    db_session.commit()

    resposta = client.post("/api/auth/registrar", json={
        "email": "convidado@example.com", "senha": "senha12345", "nome": "Convidado",
    })
    assert resposta.status_code == 201

    assert db_session.query(DeviceInvite).filter_by(email="convidado@example.com").count() == 0
    convidado = db_session.query(User).filter_by(email="convidado@example.com").first()
    membro = db_session.query(DeviceMember).filter_by(device_id=device_id, user_id=convidado.id).first()
    assert membro is not None
    assert membro.nivel == "visualizador"


def test_registrar_sem_convite_nao_cria_membership(client, db_session):
    from app.models import DeviceMember, User

    client.post("/api/auth/registrar", json={
        "email": "sem-convite@example.com", "senha": "senha12345", "nome": "Sem Convite",
    })
    usuario = db_session.query(User).filter_by(email="sem-convite@example.com").first()
    assert db_session.query(DeviceMember).filter_by(user_id=usuario.id).count() == 0
