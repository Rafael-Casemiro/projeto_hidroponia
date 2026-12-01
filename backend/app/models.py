from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    senha_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    nome: Mapped[str] = mapped_column(String(255), nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class Device(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_secret_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    apelido: Mapped[str] = mapped_column(String(255), nullable=False)
    ultimo_visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeviceMember(Base):
    __tablename__ = "device_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    nivel: Mapped[str] = mapped_column(String(20), nullable=False)  # "admin" | "visualizador"


class Leitura(Base):
    __tablename__ = "leituras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    ph: Mapped[float | None] = mapped_column(Float, nullable=True)
    ce: Mapped[float | None] = mapped_column(Float, nullable=True)
    tds: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperatura: Mapped[float | None] = mapped_column(Float, nullable=True)
    nivel: Mapped[str | None] = mapped_column(String(20), nullable=True)


class LogComando(Base):
    __tablename__ = "log_comandos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    rele: Mapped[str] = mapped_column(String(50), nullable=False)
    acao: Mapped[str] = mapped_column(String(255), nullable=False)  # "ligar" | "desligar" | JSON payload
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class DeviceEstado(Base):
    """Último estado reportado pelo próprio dispositivo pelo WebSocket (modo e relés
    em devices/{id}/estado, online/offline em devices/{id}/status).

    Tabela própria em vez de colunas novas em `devices`: create_all só cria
    tabelas que ainda não existem, não altera as já criadas no Supabase."""
    __tablename__ = "device_estado"

    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), primary_key=True)
    modo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    reles: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON {"motobomba": true, ...}
    estado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    online: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    status_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventoRele(Base):
    """Histórico de acionamentos dos relés, montado a partir das mudanças no
    estado reportado pela placa: inclui o que a automação ligou e desligou
    sozinha, que não passa pelo log_comandos (só comandos do painel).

    O horário é o da chegada ao servidor (a placa não tem relógio de
    verdade). Mudanças feitas com a placa offline não viram eventos
    individuais: ao reconectar, só a diferença para o último estado conhecido
    é registrada."""
    __tablename__ = "eventos_reles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False, index=True)
    rele: Mapped[str] = mapped_column(String(50), nullable=False)
    ligado: Mapped[bool] = mapped_column(Boolean, nullable=False)
    modo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # "automacao" | "manual" | "limite_manual" | "seguranca" | "inicializacao";
    # None em firmware que ainda não informa a origem.
    origem: Mapped[str | None] = mapped_column(String(20), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class DeviceInvite(Base):
    __tablename__ = "device_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
