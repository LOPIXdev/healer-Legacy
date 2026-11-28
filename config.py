# -*- coding: utf-8 -*-
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# --- Credentials ---
TELEGRAM_TOKEN  = os.getenv("TELEGRAM_BOT_TOKEN", "")
GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")

# --- Paths ---
DB_PATH         = os.getenv("DB_PATH",      str(BASE_DIR / "data/db/healer.sqlite"))
CHROMA_PATH     = os.getenv("CHROMA_PATH",  str(BASE_DIR / "data/db/chroma"))
CLOPAI_DIR      = BASE_DIR / "data/clopai_export"

# --- Models ---
MODEL_FORMULATOR = "gemini-2.5-pro"
MODEL_RESPONDER  = "gemini-2.5-pro"
MODEL_CLASSIFIER = "gemini-2.5-flash"
MODEL_SUMMARY    = "gemini-2.5-flash"
MODEL_FORMULATOR_FALLBACK = "gemini-2.5-flash"
MODEL_RESPONDER_FALLBACK  = "gemini-2.5-flash"
MODEL_CLASSIFIER_FALLBACK = "gemini-2.5-flash"

# --- Session ---
INACTIVITY_TIMEOUT_SEC = 1800   # 30 dk
SESSION_MAX_MESSAGES   = 40

# --- Rate limiting ---
RATE_LIMIT_MESSAGES   = 20
RATE_LIMIT_WINDOW_SEC = 60

# --- Scheduled tasks ---
WEEKLY_CLOPAI_WEEKDAY = 0   # Pazartesi
WEEKLY_CLOPAI_HOUR    = 9
