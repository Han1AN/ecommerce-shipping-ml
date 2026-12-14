import os
from pathlib import Path
import psycopg2
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def get_connection():
    """PostgreSQL veritabanına yeni bir bağlantı döndürür."""
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "ecommerce_shipping"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres123"),
    )


def get_lookup_maps(cursor):
    """Lookup tablolarındaki metin -> ID eşleşmelerini sözlük olarak döndürür."""
    cursor.execute("SELECT block_code, warehouse_id FROM warehouses;")
    warehouse_map = dict(cursor.fetchall())

    cursor.execute("SELECT mode_name, mode_id FROM shipment_modes;")
    mode_map = dict(cursor.fetchall())

    cursor.execute("SELECT level_name, importance_id FROM product_importances;")
    importance_map = dict(cursor.fetchall())

    return warehouse_map, mode_map, importance_map