from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

NomeRele = Literal["motobomba", "valvula", "bomba_ph_up", "bomba_ph_down"]
ModoOperacao = Literal["AUTOMATICO", "MANUAL"]
OrigemMudanca = Literal["automacao", "manual", "limite_manual", "seguranca", "inicializacao"]


class RegistrarUsuarioRequest(BaseModel):
    email: EmailStr
    senha: str = Field(min_length=8)
    nome: str


class UsuarioResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    nome: str


class LoginRequest(BaseModel):
    email: EmailStr
    senha: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class CriarDeviceRequest(BaseModel):
    apelido: str


class DeviceCriadoResponse(BaseModel):
    device_id: str
    device_secret: str
    apelido: str
    servidor_host: str


class DeviceResponse(BaseModel):
    device_id: str
    apelido: str
    nivel: str
    ultimo_visto_em: datetime | None


class TelemetriaRequest(BaseModel):
    ph: float | None = None
    ce: float | None = None
    tds: float | None = None
    temperatura: float | None = None
    nivel: str | None = None
    # Leitura guardada pela placa enquanto estava sem servidor: há quantos
    # segundos ela foi feita (a placa não tem relógio de verdade, então o
    # horário é calculado na chegada). None = leitura atual.
    atraso_s: int | None = Field(default=None, ge=0, le=86400)


class LeituraResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    ph: float | None
    ce: float | None
    tds: float | None
    temperatura: float | None
    nivel: str | None


class ComandoRequest(BaseModel):
    rele: NomeRele
    acao: Literal["ligar", "desligar"]


class SetpointsRequest(BaseModel):
    ph_min: float
    ph_max: float
    ce_min: float = Field(ge=0, le=10)
    ce_max: float = Field(gt=0, le=10)
    intervalo_bomba: int

    @model_validator(mode="after")
    def _faixa_de_ce_valida(self):
        if self.ce_min >= self.ce_max:
            raise ValueError("ce_min precisa ser menor que ce_max")
        return self


class ModoOperacaoRequest(BaseModel):
    modo: str  # "AUTOMATICO" | "MANUAL"


class ConfiguracaoResponse(BaseModel):
    ph_min: float
    ph_max: float
    ce_min: float
    ce_max: float
    intervalo_bomba: int
    modo_operacao: str


class EstadoReportado(BaseModel):
    """Estado (modo + relés) reportado pelo ESP32."""
    modo: ModoOperacao
    reles: dict[NomeRele, bool]
    # O que causou a última mudança de relé (firmware a partir de 30/11/2026).
    origem: OrigemMudanca | None = None


class EventoReleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    rele: str
    ligado: bool
    modo: str | None
    origem: str | None


class EstadoResponse(BaseModel):
    modo: str | None
    reles: dict[str, bool] | None
    online: bool | None
    atualizado_em: datetime | None


class ConvidarMembroRequest(BaseModel):
    email: EmailStr


class MembroResponse(BaseModel):
    user_id: int
    nome: str
    email: str
    nivel: str


class ConvidarMembroResponse(BaseModel):
    status: str  # "membro_adicionado" | "convite_pendente"
    membro: MembroResponse | None = None
