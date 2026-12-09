import os
import secrets
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Any, List

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.dirname(APP_DIR)
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="allow")
    
    APP_NAME: str = "MR PHOTOWALA & KINNU CLICKS API"
    DEBUG: bool = True
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    
    # Database
    DATABASE_PATH: str = os.path.join(BACKEND_DIR, "lensframe.db")
    DATABASE_URL: str = ""  # PostgreSQL connection string for production (e.g. Supabase / Render Postgres)
    DATABASE_POOL_SIZE: int = 5
    DATABASE_MAX_OVERFLOW: int = 10
    DATABASE_TIMEOUT_SECONDS: int = 30
    
    # Security (must be explicitly configured in production; ephemeral in non-production if unset)
    JWT_SECRET: str = ""
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 24
    
    # Default Bootstrap Admin (must be explicitly configured before bootstrapping an empty DB)
    INITIAL_ADMIN_USERNAME: str = "admin"
    INITIAL_ADMIN_EMAIL: str = "admin@lensframe.com"
    INITIAL_ADMIN_PASSWORD: str = ""
    
    # Uploads & Object Storage
    UPLOAD_DIR: str = os.path.join(BACKEND_DIR, "uploads")
    MAX_UPLOAD_SIZE_MB: int = 25
    STORAGE_BACKEND: str = "local"  # "local" (development), "r2", or "imagekit"
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET_NAME: str = ""
    R2_PUBLIC_BASE_URL: str = ""
    IMAGEKIT_PUBLIC_KEY: str = ""
    IMAGEKIT_PRIVATE_KEY: str = ""
    IMAGEKIT_URL_ENDPOINT: str = ""
    
    # Notification & Mail
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    NOTIFY_EMAIL: str = "mrphotowala@gmail.com"


    # Environment
    ENVIRONMENT: str = "development"

    def model_post_init(self, __context: Any) -> None:
        if not self.is_production and not self.JWT_SECRET.strip():
            # Ephemeral per-process signing key for local dev/test only; never a hardcoded fallback.
            self.JWT_SECRET = secrets.token_urlsafe(48)

    @property
    def is_production(self) -> bool:
        return (
            self.ENVIRONMENT.lower() == "production" or
            os.getenv("ENVIRONMENT", "").lower() == "production"
        )

    def validate_production_config(self) -> None:
        """Strict security validation for production mode."""
        if not self.is_production:
            return

        errors = []
        KNOWN_INSECURE_JWT = {
            "lensframe-super-secret-key-change-in-production-2026-secure-token",
            "replace-with-a-random-secure-secret-key-at-least-32-chars",
            "<REQUIRED_GENERATE_RANDOM_32_PLUS_CHAR_SECRET>",
            "change-me-in-production",
            "secret",
        }
        if not self.JWT_SECRET or not self.JWT_SECRET.strip():
            errors.append("Production deployment requires a non-empty JWT_SECRET.")
        elif self.JWT_SECRET in KNOWN_INSECURE_JWT:
            errors.append("Production deployment requires a unique, non-default JWT_SECRET.")
        elif len(self.JWT_SECRET) < 32:
            errors.append("JWT_SECRET must be at least 32 characters in production.")

        KNOWN_INSECURE_PASSWORDS = {
            "LensFrame@2026!",
            "ChangeThisPasswordPromptly123!",
            "<REQUIRED_SET_STRONG_INITIAL_ADMIN_PASSWORD>",
            "admin",
            "admin123",
            "password",
            "changeme",
        }
        if not self.INITIAL_ADMIN_PASSWORD or not self.INITIAL_ADMIN_PASSWORD.strip():
            errors.append("Production deployment requires an explicitly configured INITIAL_ADMIN_PASSWORD.")
        elif self.INITIAL_ADMIN_PASSWORD in KNOWN_INSECURE_PASSWORDS:
            errors.append("Production deployment requires an explicitly configured, non-default INITIAL_ADMIN_PASSWORD.")
        elif not validate_password_strength(self.INITIAL_ADMIN_PASSWORD):
            errors.append("INITIAL_ADMIN_PASSWORD must be at least 12 characters and contain uppercase, lowercase, digit, and special character.")

        if self.DEBUG is True:
            errors.append("DEBUG must be set to False in production.")

        if not self.CORS_ORIGINS or not self.CORS_ORIGINS.strip():
            errors.append("Production deployment requires explicitly configured CORS_ORIGINS.")
        elif "*" in self.cors_list:
            errors.append("Wildcard '*' in CORS_ORIGINS is prohibited in production when credentials are enabled.")

        # Production Database Validation
        if not self.DATABASE_URL or not self.DATABASE_URL.strip():
            errors.append("Production deployment requires an explicitly configured DATABASE_URL.")
        else:
            db_url_clean = self.DATABASE_URL.strip()
            if db_url_clean.lower().startswith("sqlite"):
                errors.append("Production DATABASE_URL cannot be SQLite. Managed PostgreSQL is required.")
            elif "://" not in db_url_clean:
                errors.append(f"Invalid DATABASE_URL format '{db_url_clean}'. Expected PostgreSQL URL.")
            else:
                db_scheme = db_url_clean.split("://")[0].lower()
                if db_scheme not in ["postgresql", "postgres"]:
                    errors.append(f"Production DATABASE_URL must use PostgreSQL scheme ('postgresql://' or 'postgres://'), got '{db_scheme}'.")

        # Object Storage Validation (production must use persistent remote storage: R2 or ImageKit)
        storage_backend = (self.STORAGE_BACKEND or "").strip().lower()
        if storage_backend not in {"r2", "imagekit"}:
            errors.append(
                f"Production deployment requires STORAGE_BACKEND='r2' or 'imagekit' for persistent media storage (got '{self.STORAGE_BACKEND}')."
            )
        elif storage_backend == "r2":
            r2_fields = {
                "R2_ACCOUNT_ID": self.R2_ACCOUNT_ID,
                "R2_ACCESS_KEY_ID": self.R2_ACCESS_KEY_ID,
                "R2_SECRET_ACCESS_KEY": self.R2_SECRET_ACCESS_KEY,
                "R2_BUCKET_NAME": self.R2_BUCKET_NAME,
                "R2_PUBLIC_BASE_URL": self.R2_PUBLIC_BASE_URL,
            }
            for env_name, val in r2_fields.items():
                cleaned_val = (val or "").strip()
                if not cleaned_val or cleaned_val.startswith("<REQUIRED"):
                    errors.append(f"Production deployment requires a valid {env_name} when STORAGE_BACKEND='r2'.")
            pub_url = (self.R2_PUBLIC_BASE_URL or "").strip()
            if pub_url and not pub_url.startswith("https://"):
                errors.append("R2_PUBLIC_BASE_URL must use 'https://' in production.")
        elif storage_backend == "imagekit":
            ik_fields = {
                "IMAGEKIT_PUBLIC_KEY": self.IMAGEKIT_PUBLIC_KEY,
                "IMAGEKIT_PRIVATE_KEY": self.IMAGEKIT_PRIVATE_KEY,
                "IMAGEKIT_URL_ENDPOINT": self.IMAGEKIT_URL_ENDPOINT,
            }
            for env_name, val in ik_fields.items():
                cleaned_val = (val or "").strip()
                if not cleaned_val or cleaned_val.startswith("<REQUIRED"):
                    errors.append(f"Production deployment requires a valid {env_name} when STORAGE_BACKEND='imagekit'.")
            ik_endpoint = (self.IMAGEKIT_URL_ENDPOINT or "").strip()
            if ik_endpoint and not ik_endpoint.startswith("https://"):
                errors.append("IMAGEKIT_URL_ENDPOINT must use 'https://' in production.")

        if errors:
            raise ValueError("Production Configuration Security Errors:\n- " + "\n- ".join(errors))

    @property
    def cors_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


SPECIAL_CHARACTERS = set('!@#$%^&*(),.?":{}|<>\\-_+=~`[]/\\;')

def validate_password_strength(password: str) -> bool:
    """Validate password meets strict security policy:
    - Minimum 12 characters.
    - At least one uppercase character.
    - At least one lowercase character.
    - At least one digit.
    - At least one special character.
    """
    if not password or not isinstance(password, str) or len(password) < 12:
        return False
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_special = any(c in SPECIAL_CHARACTERS for c in password)
    return has_upper and has_lower and has_digit and has_special

settings = Settings()
