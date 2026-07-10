from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import DeviceInvite, DeviceMember, User
from app.schemas import LoginRequest, RegistrarUsuarioRequest, TokenResponse, UsuarioResponse
from app.security import criar_token_acesso, hash_senha, verificar_senha

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/registrar", response_model=UsuarioResponse, status_code=status.HTTP_201_CREATED)
def registrar(dados: RegistrarUsuarioRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == dados.email).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "E-mail já cadastrado.")
    usuario = User(email=dados.email, senha_hash=hash_senha(dados.senha), nome=dados.nome)
    db.add(usuario)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "E-mail já cadastrado.")
    db.refresh(usuario)

    convites = db.query(DeviceInvite).filter(DeviceInvite.email == usuario.email).all()
    for convite in convites:
        db.add(DeviceMember(device_id=convite.device_id, user_id=usuario.id, nivel="visualizador"))
        db.delete(convite)
    if convites:
        db.commit()

    return usuario


@router.post("/login", response_model=TokenResponse)
def login(dados: LoginRequest, db: Session = Depends(get_db)):
    usuario = db.query(User).filter(User.email == dados.email).first()
    if usuario is None or not verificar_senha(dados.senha, usuario.senha_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-mail ou senha inválidos.")
    return TokenResponse(access_token=criar_token_acesso(usuario.id))


@router.get("/me", response_model=UsuarioResponse)
def me(usuario: User = Depends(get_current_user)):
    return usuario
