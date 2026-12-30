"""
Application configuration using pydantic-settings.
Loads environment variables from .env file.
"""

from functools import lru_cache
import re
from typing import Optional
from pydantic import model_validator
from pydantic_settings import BaseSettings


def _clean_env_str(value: Optional[str], prefix: Optional[str] = None) -> Optional[str]:
    """Strip whitespace, invisible zero-width chars, quotes, and accidental KEY= prefixes."""
    if value is None:
        return None
    cleaned = value.strip().strip("\"'").replace("\u200b", "").replace("\ufeff", "").strip()
    if prefix and cleaned.startswith(prefix):
        cleaned = cleaned[len(prefix):].strip().strip("\"'")
    return cleaned


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # MongoDB (Supports local, Atlas MONGODB_URL, and Railway MONGO_URL / MONGO_PRIVATE_URL)
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGO_URL: Optional[str] = None
    MONGO_PRIVATE_URL: Optional[str] = None
    DB_NAME: str = "shree_temple"

    @model_validator(mode="after")
    def resolve_mongo_url(self) -> "Settings":
        """Automatically resolve and sanitize Railway or Cloud environment variables."""
        if self.MONGO_PRIVATE_URL:
            self.MONGODB_URL = self.MONGO_PRIVATE_URL
        elif self.MONGO_URL:
            self.MONGODB_URL = self.MONGO_URL

        for prefix in ("MONGODB_URL=", "MONGODB_URI="):
            self.MONGODB_URL = _clean_env_str(self.MONGODB_URL, prefix) or self.MONGODB_URL

        self.DB_NAME = _clean_env_str(self.DB_NAME) or "shree_temple"
        self.JWT_SECRET_KEY = _clean_env_str(self.JWT_SECRET_KEY, "JWT_SECRET_KEY=") or self.JWT_SECRET_KEY
        raw_alg = _clean_env_str(self.JWT_ALGORITHM, "JWT_ALGORITHM=") or "HS256"
        self.JWT_ALGORITHM = re.sub(r"\s+", "", raw_alg) or "HS256"
        self.ADMIN_EMAIL = _clean_env_str(self.ADMIN_EMAIL) or self.ADMIN_EMAIL
        self.ADMIN_PASSWORD = (self.ADMIN_PASSWORD or "").strip()
        self.APP_ENV = (_clean_env_str(self.APP_ENV) or "development").lower()
        self.CLOUDINARY_URL = _clean_env_str(self.CLOUDINARY_URL, "CLOUDINARY_URL=")
        self.CLOUDINARY_CLOUD_NAME = _clean_env_str(self.CLOUDINARY_CLOUD_NAME)
        self.CLOUDINARY_API_KEY = _clean_env_str(self.CLOUDINARY_API_KEY)
        self.CLOUDINARY_API_SECRET = _clean_env_str(self.CLOUDINARY_API_SECRET)
        self.APP_BASE_URL = _clean_env_str(self.APP_BASE_URL)
        self.TELEGRAM_BOT_TOKEN = _clean_env_str(self.TELEGRAM_BOT_TOKEN, "TELEGRAM_BOT_TOKEN=")
        self.TELEGRAM_CHAT_ID = _clean_env_str(self.TELEGRAM_CHAT_ID, "TELEGRAM_CHAT_ID=")
        self.ADMIN_NOTIFY_EMAIL = _clean_env_str(self.ADMIN_NOTIFY_EMAIL)
        self.RESEND_API_KEY = _clean_env_str(self.RESEND_API_KEY, "RESEND_API_KEY=")
        self.EMAIL_FROM = _clean_env_str(self.EMAIL_FROM)
        self.SMTP_HOST = _clean_env_str(self.SMTP_HOST) or "smtp.gmail.com"
        self.SMTP_USER = _clean_env_str(self.SMTP_USER)
        if self.SMTP_PASSWORD is not None:
            self.SMTP_PASSWORD = self.SMTP_PASSWORD.strip()
        return self

    # JWT
    JWT_SECRET_KEY: str = "shree-shanishwara-temple-jwt-secret-2024-dev"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Razorpay
    RAZORPAY_KEY_ID: str = "rzp_test_placeholder"
    RAZORPAY_KEY_SECRET: str = "placeholder_secret"

    # YouPI-PG Gateway (0% Fee Self-Hosted UPI Gateway & Automated Webhooks)
    YOUPI_GATEWAY_URL: Optional[str] = None
    YOUPI_PAYMENT_API_URL: Optional[str] = None
    YOUPI_CHECKOUT_URL: Optional[str] = None
    YOUPI_MERCHANT_ID: Optional[str] = None
    YOUPI_WEBHOOK_SECRET: Optional[str] = None
    YOUPI_PUBLIC_KEY: Optional[str] = None

    @property
    def youpi_api_base_url(self) -> Optional[str]:
        return self.YOUPI_PAYMENT_API_URL or self.YOUPI_GATEWAY_URL

    # Cashfree Payment Gateway
    CASHFREE_APP_ID: str = ""
    CASHFREE_SECRET_KEY: str = ""
    CASHFREE_ENV: str = "sandbox"  # "sandbox" or "production"
    CASHFREE_API_VERSION: str = "2023-08-01"

    @property
    def cashfree_base_url(self) -> str:
        if self.CASHFREE_ENV.lower() == "production":
            return "https://api.cashfree.com/pg"
        return "https://sandbox.cashfree.com/pg"

    # Admin
    ADMIN_EMAIL: str = "admin@shreeshani.com"
    ADMIN_PASSWORD: str = "Admin@123"

    # App
    APP_NAME: str = "Shree Shanishwara Swamy Temple"
    APP_ENV: str = "development"
    ALLOWED_ORIGINS: str = "*"
    ENABLE_DOCS: bool = False

    # Cloudinary persistent media storage (optional; falls back to local disk when unset)
    CLOUDINARY_URL: Optional[str] = None
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    # Admin Donation Notifications (Telegram Bot + Email via Resend or SMTP)
    APP_BASE_URL: Optional[str] = None
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_CHAT_ID: Optional[str] = None
    ADMIN_NOTIFY_EMAIL: Optional[str] = None
    RESEND_API_KEY: Optional[str] = None
    EMAIL_FROM: Optional[str] = None
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache()
def get_settings() -> Settings:
    """Cached settings instance to avoid reading .env on every call."""
    return Settings()
