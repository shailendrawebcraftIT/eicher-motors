from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', case_sensitive=False)

    project_name: str = 'Eicher Motors Map Validation API'
    api_prefix: str = '/api'

    database_url: str = Field(alias='DATABASE_URL')
    database_name: str = Field(default='eicher_motors', alias='DATABASE_NAME')

    secret_key: str = Field(alias='SECRET_KEY')
    algorithm: str = Field(default='HS256', alias='ALGORITHM')
    access_token_expire_minutes: int = Field(default=60, alias='ACCESS_TOKEN_EXPIRE_MINUTES')

    upload_dir: str = Field(default='uploads/', alias='UPLOAD_DIR')
    max_upload_size_mb: int = Field(default=20, alias='MAX_UPLOAD_SIZE_MB')

    cors_origins: str = Field(default='http://localhost:5173', alias='CORS_ORIGINS')
    admin_signup_key: str = Field(default='', alias='ADMIN_SIGNUP_KEY')
    pipeline_root: str = Field(default='../', alias='PIPELINE_ROOT')
    ingest_dpi: int = Field(default=300, alias='INGEST_DPI')
    enable_ocr: bool = Field(default=False, alias='ENABLE_OCR')

    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]

    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
