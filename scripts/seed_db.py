import os
import time
from pathlib import Path
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv

# Proje ana klasörünü bul ve .env dosyasını yükle
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"
CSV_PATH = BASE_DIR / "data" / "Train.csv"


def get_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "ecommerce_shipping"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres123"),
    )


def run_schema(cursor):
    print("[1/4] Veritabanı şeması (tablolar ve indeksler) oluşturuluyor...")
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        cursor.execute(f.read())


def seed_lookup_tables(cursor, df):
    print("[2/4] Lookup tabloları (warehouses, shipment_modes, product_importances) dolduruluyor...")

    # Depo blokları
    for block in sorted(df["Warehouse_block"].unique()):
        cursor.execute(
            "INSERT INTO warehouses (block_code) VALUES (%s) ON CONFLICT (block_code) DO NOTHING;",
            (str(block).strip(),),
        )

    # Taşıma türleri
    for mode in sorted(df["Mode_of_Shipment"].unique()):
        cursor.execute(
            "INSERT INTO shipment_modes (mode_name) VALUES (%s) ON CONFLICT (mode_name) DO NOTHING;",
            (str(mode).strip(),),
        )

    # Ürün önem seviyeleri
    importance_ranks = {"low": 1, "medium": 2, "high": 3}
    for level, rank in importance_ranks.items():
        cursor.execute(
            """
            INSERT INTO product_importances (level_name, priority_rank)
            VALUES (%s, %s)
            ON CONFLICT (level_name) DO NOTHING;
            """,
            (level, rank),
        )

    # ID eşleştirme sözlüklerini veritabanından geri oku
    cursor.execute("SELECT block_code, warehouse_id FROM warehouses;")
    warehouse_map = dict(cursor.fetchall())

    cursor.execute("SELECT mode_name, mode_id FROM shipment_modes;")
    mode_map = dict(cursor.fetchall())

    cursor.execute("SELECT level_name, importance_id FROM product_importances;")
    importance_map = dict(cursor.fetchall())

    return warehouse_map, mode_map, importance_map


def seed_shipments(cursor, df, warehouse_map, mode_map, importance_map):
    print(f"[3/4] {len(df)} adet kargo kaydı PostgreSQL'e aktarılıyor...")

    rows = [
        (
            int(row["ID"]),
            warehouse_map[str(row["Warehouse_block"]).strip()],
            mode_map[str(row["Mode_of_Shipment"]).strip()],
            importance_map[str(row["Product_importance"]).strip().lower()],
            int(row["Customer_care_calls"]),
            int(row["Customer_rating"]),
            float(row["Cost_of_the_Product"]),
            int(row["Prior_purchases"]),
            str(row["Gender"]).strip().upper(),
            float(row["Discount_offered"]),
            int(row["Weight_in_gms"]),
            int(row["Reached.on.Time_Y.N"]),
        )
        for _, row in df.iterrows()
    ]

    insert_sql = """
        INSERT INTO shipments (
            original_id,
            warehouse_id,
            mode_id,
            importance_id,
            customer_care_calls,
            customer_rating,
            cost_of_product,
            prior_purchases,
            gender,
            discount_offered,
            weight_in_gms,
            is_delayed
        )
        VALUES %s
        ON CONFLICT (original_id) DO NOTHING;
    """

    execute_values(cursor, insert_sql, rows, page_size=1000)


def print_verification(cursor):
    print("[4/4] Doğrulama sorguları çalıştırılıyor...")
    cursor.execute("SELECT COUNT(*) FROM shipments;")
    total = cursor.fetchone()[0]

    cursor.execute(
        """
        SELECT is_delayed, COUNT(*)
        FROM shipments
        WHERE is_delayed IS NOT NULL
        GROUP BY is_delayed
        ORDER BY is_delayed;
        """
    )
    dist = dict(cursor.fetchall())

    print("\n" + "=" * 50)
    print("VERİTABANI AKTARIMI BAŞARIYLA TAMAMLANDI!")
    print(f"Toplam Kargo Kaydı     : {total}")
    print(f"Zamanında Ulaşan (0)   : {dist.get(0, 0)}")
    print(f"Geciken (1)            : {dist.get(1, 0)}")
    print("=" * 50)


def main():
    start_time = time.time()

    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"Train.csv bulunamadı! Lütfen dosyayı şuraya koyun: {CSV_PATH}"
        )

    df = pd.read_csv(CSV_PATH)
    conn = get_connection()

    try:
        with conn:
            with conn.cursor() as cursor:
                run_schema(cursor)
                warehouse_map, mode_map, importance_map = seed_lookup_tables(cursor, df)
                seed_shipments(cursor, df, warehouse_map, mode_map, importance_map)
                print_verification(cursor)
        elapsed = time.time() - start_time
        print(f"Toplam süre: {elapsed:.2f} saniye")
    finally:
        conn.close()


if __name__ == "__main__":
    main()