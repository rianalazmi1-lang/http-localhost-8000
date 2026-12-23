"""Konfigurasi aplikasi SOBAT DINKES (Backend-only, tanpa secret di frontend)."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))
DATA_DIR = Path("/tmp/sobat_dinkes_data") if IS_VERCEL else (BASE_DIR / "data")
UPLOAD_DIR = DATA_DIR / "uploads"
REFERENSI_DIR = BASE_DIR / "Referensi"
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = (DATA_DIR / "assets") if IS_VERCEL else (STATIC_DIR / "assets")
SEED_DB_PATH = BASE_DIR / "data" / "seed_sobat_dinkes.db"
DB_PATH = Path(os.getenv("SOBAT_DB_PATH", str(DATA_DIR / "sobat_dinkes.db")))
_RAW_PG_URL = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip()
DATABASE_URL = "" if os.getenv("SOBAT_DB_PATH") else _RAW_PG_URL
IS_POSTGRES = bool(DATABASE_URL.startswith(("postgres://", "postgresql://")))

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR.mkdir(parents=True, exist_ok=True)

APP_ENV = os.getenv("APP_ENV", "development")
APP_SECRET_KEY = os.getenv("APP_SECRET_KEY", "sobat-dinkes-deli-serdang-dev-secret-2026")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "AdminDinkesDS2026!")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

DATA_RETENTION_DAYS = int(os.getenv("DATA_RETENTION_DAYS", "365"))
TOKEN_EXPIRE_SECONDS = 60 * 60 * 8  # 8 jam

FALLBACK_NOT_FOUND_MESSAGE = (
    "Maaf, informasi tersebut belum dapat kami pastikan karena belum ditemukan "
    "dalam dokumen resmi yang tersedia. Untuk mendapatkan informasi yang akurat, "
    "silakan menghubungi perangkat daerah terkait."
)

DISCLAIMER_TEXT = (
    "Informasi dari SOBAT DINKES merupakan panduan awal berdasarkan dokumen resmi "
    "yang tersedia di basis pengetahuan. Untuk urusan yang memerlukan keputusan resmi "
    "atau pemeriksaan dokumen pribadi, harap konfirmasi langsung ke perangkat daerah terkait."
)

CATEGORIES = [
    "Kesehatan",
    "Pelayanan Publik",
    "Administrasi Pemerintahan",
    "Perizinan",
    "Pajak Daerah",
    "Kepegawaian",
    "Pendidikan",
    "Informasi Pemerintahan",
    "Lainnya",
]

CATEGORY_OPD_MAP = {
    "Kesehatan": "Dinas Kesehatan Kabupaten Deli Serdang",
    "Pelayanan Publik": "Bagian Organisasi Setdakab / Mal Pelayanan Publik Deli Serdang",
    "Administrasi Pemerintahan": "Sekretariat Daerah Kabupaten Deli Serdang",
    "Perizinan": "Dinas Penanaman Modal dan Pelayanan Terpadu Satu Pintu (DPMPTSP) Deli Serdang",
    "Pajak Daerah": "Badan Pendapatan Daerah (Bapenda) Kabupaten Deli Serdang",
    "Kepegawaian": "Badan Kepegawaian dan Pengembangan Sumber Daya Manusia (BKPSDM) Deli Serdang",
    "Pendidikan": "Dinas Pendidikan Kabupaten Deli Serdang",
    "Informasi Pemerintahan": "Dinas Komunikasi, Informatika, Statistik dan Persandian (Diskominfostan) Deli Serdang",
    "Lainnya": "Perangkat Daerah Terkait Kabupaten Deli Serdang",
}
