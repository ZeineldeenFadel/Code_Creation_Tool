import os
from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "Clinical Procedure Knowledge Base (CPKB)"
    
    # Supabase Database Settings
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str
    DATABASE_URL: str  # Direct connection string for SQLAlchemy
    
    # Groq API Settings
    GROQ_API_KEY: str
    GROQ_DEFAULT_MODEL: str = "meta-llama/llama-4-maverick"
    GROQ_FALLBACK_MODEL: str = "meta-llama/llama-4-scout"
    
    # Google Sheets Settings
    GOOGLE_SERVICE_ACCOUNT_JSON: Optional[str] = None
    GOOGLE_SHEET_WEBAPP_URL: Optional[str] = None
    
    # CORS Settings
    BACKEND_CORS_ORIGINS: str = "*"

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()

