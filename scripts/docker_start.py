import os
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import get_connection

SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"
ACTIVE_MODEL_PATH = BASE_DIR / "ml" / "saved_models" / "active_model.joblib"


def wait_for_postgres(max_retries=30, delay=2):
    """PostgreSQL servisi bağlantıya hazır olana kadar bekler."""
    for attempt in range(1, max_retries + 1):
        try:
            conn = get_connection()
            conn.close()
            print("[DOCKER] PostgreSQL bağlantısı başarılı!")
            return
        except Exception as exc:
            print(f"[DOCKER] PostgreSQL bekleniyor ({attempt}/{max_retries})... ({exc})")
            time.sleep(delay)
    raise RuntimeError("PostgreSQL belirtilen sürede hazır olmadı.")


def initialize_database_and_model():
    """İlk açılışta tabloları, 10.999 veriyi ve aktif ML modelini otomatik hazırlar."""
    conn = get_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
                    cursor.execute(f.read())

                cursor.execute("SELECT COUNT(*) FROM shipments WHERE is_delayed IS NOT NULL;")
                shipment_count = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM model_runs WHERE is_active = TRUE;")
                active_model_count = cursor.fetchone()[0]
    finally:
        conn.close()

    if shipment_count == 0:
        print("[DOCKER] Veritabanı boş, Train.csv kayıtları yükleniyor...")
        subprocess.run([sys.executable, str(BASE_DIR / "scripts" / "seed_db.py")], check=True)
    else:
        print(f"[DOCKER] Veritabanında {shipment_count} etiketli kargo kaydı zaten mevcut.")

    if active_model_count == 0 or not ACTIVE_MODEL_PATH.exists():
        print("[DOCKER] Aktif ML modeli bulunamadı, PostgreSQL verisiyle eğitim başlatılıyor...")
        subprocess.run([sys.executable, str(BASE_DIR / "ml" / "train.py")], check=True)
    else:
        print("[DOCKER] Aktif ML modeli hazır, eğitim adımı atlandı.")


def start_server():
    """Flask uygulamasını üretim (production) WSGI sunucusu Gunicorn ile başlatır."""
    port = os.getenv("PORT", "5000")
    print(f"[DOCKER] Gunicorn sunucusu 0.0.0.0:{port} üzerinde başlatılıyor...")
    os.execvp(
        "gunicorn",
        [
            "gunicorn",
            "--bind",
            f"0.0.0.0:{port}",
            "--workers",
            "1",
            "--threads",
            "4",
            "--timeout",
            "120",
            "app:app",
        ],
    )


if __name__ == "__main__":
    wait_for_postgres()
    initialize_database_and_model()
    start_server()