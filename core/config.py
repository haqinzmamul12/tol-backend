from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="core/.env")
    
    # API Configuration
    api_base_url: str = Field(default="http://localhost:8000", json_schema_extra={"env": "API_BASE_URL"})
    
    # Application Settings
    app_name: str = Field(default="Telecom Order Lifecycle", json_schema_extra={"env": "APP_NAME"})
    app_version: str = Field(default="1.0.0", json_schema_extra={"env": "APP_VERSION"})
    debug_mode: bool = Field(default=True, json_schema_extra={"env": "DEBUG_MODE"})
    
    # Authentication Settings
    session_cookie_name: str = Field(default="telecom_session", json_schema_extra={"env": "SESSION_COOKIE_NAME"})
    
    # Frontend Settings
    frontend_port: int = Field(default=8501, json_schema_extra={"env": "FRONTEND_PORT"})

    # Vercel Blob Ingestion Settings
    blob_read_write_token: str = Field(default="", json_schema_extra={"env": "BLOB_READ_WRITE_TOKEN"})
    vercel_blob_url: str = Field(default="", json_schema_extra={"env": "VERCEL_BLOB_URL"})

    # Cohere settings 
    cohere_api_key: str = Field(default="", json_schema_extra={"env": "COHERE_API_KEY"})

    # Unstructured.io settings
    unstructured_api_key: str = Field(default="", json_schema_extra={"env": "UNSTRUCTURED_API_KEY"})
    unstructured_api_url: str = Field(default="https://transform.unstructured.io", json_schema_extra={"env": "UNSTRUCTURED_API_URL"})


# Singleton instance
settings = Settings()