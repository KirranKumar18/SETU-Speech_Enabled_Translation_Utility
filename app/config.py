import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file if available
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

class Settings:
    PROJECT_NAME: str = "SETU - Speech-Enabled Translation Utility"
    VERSION: str = "1.0.0"
    
    # Twilio Configuration
    TWILIO_ACCOUNT_SID: str = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN: str = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_PHONE_NUMBER: str = os.getenv("TWILIO_PHONE_NUMBER", "")

    # Exotel Telephony Configuration (supports lowercase keys from .env and uppercase aliases)
    EXOTEL_API_KEY: str = os.getenv("EXOTEL_API_KEY") or os.getenv("exotel_username", "")
    EXOTEL_API_TOKEN: str = os.getenv("EXOTEL_API_TOKEN") or os.getenv("exotel_password", "")
    EXOTEL_PHONE_NUMBER: str = os.getenv("EXOTEL_PHONE_NUMBER") or os.getenv("exotel_no", "")
    EXOTEL_ACCOUNT_SID: str = os.getenv("EXOTEL_ACCOUNT_SID") or os.getenv("exotel_sid", "")
    EXOTEL_SUBDOMAIN: str = os.getenv("EXOTEL_SUBDOMAIN", "api.in.exotel.com")
    EXOTEL_FLOW_ID: str = os.getenv("EXOTEL_FLOW_ID") or os.getenv("exotel_flow_id", "")

    # Google Cloud Text-to-Speech
    GOOGLE_APPLICATION_CREDENTIALS: str = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")

    # Speech-to-Text Whisper Configuration
    WHISPER_MODEL_SIZE: str = os.getenv("WHISPER_MODEL_SIZE", "base")

    # Runtime environment detection (Vercel serverless has read-only /var/task and writable /tmp)
    IS_VERCEL: bool = bool(os.getenv("VERCEL"))

    # Base URL for static file serving to Twilio / Exotel / Web clients
    _vercel_host: str = os.getenv("VERCEL_PROJECT_PRODUCTION_URL") or os.getenv("VERCEL_URL") or ""
    _default_base_url: str = f"https://{_vercel_host}" if _vercel_host else "http://localhost:8000"
    BASE_URL: str = (os.getenv("BASE_URL") or _default_base_url).rstrip('/')
    ANNOUNCER_URL: str = os.getenv("ANNOUNCER_URL", "http://127.0.0.1:8001").rstrip('/')

    # Storage Paths
    BASE_DIR: Path = Path(__file__).resolve().parent.parent
    STATIC_DIR: Path = BASE_DIR / "static"
    AUDIO_DIR: Path = Path("/tmp/setu_static/audio") if IS_VERCEL else (STATIC_DIR / "audio")
    EXOTEL_AUDIO_DIR: Path = AUDIO_DIR / "exotel"
    CACHE_DB_PATH: str = os.getenv(
        "CACHE_DB_PATH",
        "/tmp/setu_cache.db" if IS_VERCEL else str(BASE_DIR / "setu_cache.db"),
    )

    # Numeric Station Codes (with shorthand & legacy aliases for backward compatibility)
    STATION_CODES = {
        "101": {"code": "101", "name": "New Delhi Junction", "short": "1"},
        "102": {"code": "102", "name": "Chennai Central", "short": "2"},
        "103": {"code": "103", "name": "KSR Bengaluru City", "short": "3"},
        "104": {"code": "104", "name": "Mumbai CSMT", "short": "4"},
    }
    STATION_ALIASES = {
        "1": "101", "101": "101", "NDLS": "101",
        "2": "102", "102": "102", "MAS": "102",
        "3": "103", "103": "103", "SBC": "103",
        "4": "104", "104": "104", "CSMT": "104",
    }
    DEFAULT_STATION_CODE: str = "101"

    @classmethod
    def normalize_station_code(cls, raw_code: str) -> str:
        cleaned = (raw_code or "").strip().upper()
        if not cleaned:
            return cls.DEFAULT_STATION_CODE
        return cls.STATION_ALIASES.get(cleaned, cleaned)

    # Language Keypad Mappings (DTMF -> Language Code & Display Name)
    LANGUAGE_KEYPAD_MAP = {
        "1": {"code": "hi", "name": "Hindi", "bengali": "हिन्दी"},
        "2": {"code": "ta", "name": "Tamil", "bengali": "தமிழ்"},
        "3": {"code": "te", "name": "Telugu", "bengali": "తెలుగు"},
        "4": {"code": "kn", "name": "Kannada", "bengali": "கன்னட"},
        "5": {"code": "mr", "name": "Marathi", "bengali": "मराठी"},
        "6": {"code": "bn", "name": "Bengali", "bengali": "বাংলা"},
        "7": {"code": "gu", "name": "Gujarati", "bengali": "ગુજરાતી"},
        "8": {"code": "ml", "name": "Malayalam", "bengali": "മലയാളം"},
        "9": {"code": "pa", "name": "Punjabi", "bengali": "ਪੰਜਾਬੀ"}
    }

    # Supported language list
    SUPPORTED_LANGUAGES = {
        "hi": "Hindi",
        "ta": "Tamil",
        "te": "Telugu",
        "kn": "Kannada",
        "mr": "Marathi",
        "bn": "Bengali",
        "gu": "Gujarati",
        "ml": "Malayalam",
        "pa": "Punjabi",
        "or": "Odia",
        "en": "English"
    }

settings = Settings()

# Ensure directories exist
settings.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
settings.EXOTEL_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
