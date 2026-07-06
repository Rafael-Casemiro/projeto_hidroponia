from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str
    jwt_expire_minutes: int = 1440
    mqtt_host: str
    mqtt_port: int = 8883
    mqtt_username: str
    mqtt_password: str
    cors_origins: str = "*"


def get_settings() -> Settings:
    return Settings()
