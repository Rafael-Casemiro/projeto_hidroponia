from app.models import User, Device, DeviceMember, DeviceInvite, Leitura, LogComando


def test_tabelas_esperadas_existem_no_metadata():
    nomes_tabela = set(User.metadata.tables.keys())
    assert nomes_tabela == {
        "users", "devices", "device_members", "device_invites", "leituras", "log_comandos",
        "device_estado", "eventos_reles",
    }


def test_round_trip_usuario_e_device(db_session):
    usuario = User(email="a@b.com", senha_hash="hash", nome="Fulano")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)

    device = Device(
        device_id="dev_00000001",
        device_secret_hash="hash-secret",
        owner_user_id=usuario.id,
        apelido="Estufa 1",
    )
    membro = DeviceMember(device_id=device.device_id, user_id=usuario.id, nivel="admin")
    db_session.add_all([device, membro])
    db_session.commit()

    device_recarregado = db_session.get(Device, "dev_00000001")
    assert device_recarregado.owner_user_id == usuario.id
    assert device_recarregado.ultimo_visto_em is None


def test_leitura_e_log_comando_referenciam_device(db_session):
    usuario = User(email="c@d.com", senha_hash="hash", nome="Ciclana")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)

    device = Device(device_id="dev_00000002", device_secret_hash="h", owner_user_id=usuario.id, apelido="Estufa 2")
    db_session.add(device)
    db_session.commit()

    leitura = Leitura(device_id=device.device_id, ph=6.1, ce=1.8, tds=900, temperatura=24.0, nivel="CHEIO")
    log = LogComando(device_id=device.device_id, user_id=usuario.id, rele="motobomba", acao="ligar")
    db_session.add_all([leitura, log])
    db_session.commit()

    assert db_session.query(Leitura).filter_by(device_id=device.device_id).count() == 1
    assert db_session.query(LogComando).filter_by(device_id=device.device_id).count() == 1


def test_device_invite_round_trip(db_session):
    usuario = User(email="dono-invite@example.com", senha_hash="hash", nome="Dono Invite")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)

    device = Device(
        device_id="dev_00000003",
        device_secret_hash="hash-secret",
        owner_user_id=usuario.id,
        apelido="Estufa Invite",
    )
    db_session.add(device)
    db_session.commit()

    convite = DeviceInvite(device_id=device.device_id, email="convidado@example.com")
    db_session.add(convite)
    db_session.commit()

    convite_recarregado = db_session.query(DeviceInvite).filter_by(email="convidado@example.com").first()
    assert convite_recarregado is not None
    assert convite_recarregado.device_id == "dev_00000003"
    assert convite_recarregado.criado_em is not None
