import sys
import time
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

# Proje kök dizinini Python arama yoluna ekle (python ml/train.py çalışsın diye)
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import get_connection

MODEL_DIR = BASE_DIR / "ml" / "saved_models"
ACTIVE_MODEL_PATH = MODEL_DIR / "active_model.joblib"

CATEGORICAL_FEATURES = [
    "warehouse_block",
    "mode_of_shipment",
    "product_importance",
    "gender",
]

NUMERIC_FEATURES = [
    "customer_care_calls",
    "customer_rating",
    "cost_of_product",
    "prior_purchases",
    "discount_offered",
    "weight_in_gms",
]

TARGET_COLUMN = "is_delayed"

FETCH_TRAINING_SQL = """
SELECT
    w.block_code AS warehouse_block,
    m.mode_name AS mode_of_shipment,
    p.level_name AS product_importance,
    s.gender,
    s.customer_care_calls,
    s.customer_rating,
    s.cost_of_product,
    s.prior_purchases,
    s.discount_offered,
    s.weight_in_gms,
    s.is_delayed
FROM shipments s
INNER JOIN warehouses w ON s.warehouse_id = w.warehouse_id
INNER JOIN shipment_modes m ON s.mode_id = m.mode_id
INNER JOIN product_importances p ON s.importance_id = p.importance_id
WHERE s.is_delayed IS NOT NULL;
"""


def fetch_training_data_from_db():
    """Eğitim verisini doğrudan PostgreSQL'den SQL JOIN sorgusuyla çeker."""
    start = time.perf_counter()
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(FETCH_TRAINING_SQL)
            rows = cursor.fetchall()
            col_names = [desc[0] for desc in cursor.description]
    finally:
        conn.close()

    sql_fetch_ms = round((time.perf_counter() - start) * 1000, 2)
    df = pd.DataFrame(rows, columns=col_names)
    return df, sql_fetch_ms


def clean_dataframe(df):
    """Temel veri temizleme ve tip dönüşümlerini uygular."""
    initial_count = len(df)
    df = df.dropna().copy()

    # PostgreSQL NUMERIC sütunları Decimal gelir; sayısal işlemleri hızlandırmak için float'a çevir
    for col in NUMERIC_FEATURES:
        df[col] = df[col].astype(float)

    for col in CATEGORICAL_FEATURES:
        df[col] = df[col].astype(str).str.strip()

    df[TARGET_COLUMN] = df[TARGET_COLUMN].astype(int)

    cleaned_count = len(df)
    dropped = initial_count - cleaned_count
    if dropped > 0:
        print(f"Temizleme: {dropped} eksik satır çıkarıldı.")
    return df


def build_preprocessor():
    """Sayısal normalizasyon (StandardScaler) ve kategorik kodlama (OneHotEncoder) pipeline'ı."""
    return ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES),
        ]
    )


def get_candidate_models():
    """Karşılaştırılacak 4 sınıflandırma algoritması."""
    return {
        "LogisticRegression": LogisticRegression(max_iter=1000, random_state=42),
        "KNeighborsClassifier": KNeighborsClassifier(n_neighbors=11),
        "RandomForestClassifier": RandomForestClassifier(
            n_estimators=200,
            max_depth=8,
            min_samples_leaf=5,
            random_state=42,
            n_jobs=-1,
        ),
        "GradientBoostingClassifier": GradientBoostingClassifier(
            n_estimators=150,
            learning_rate=0.05,
            max_depth=3,
            random_state=42,
        ),
    }


def train_and_evaluate_models():
    """
    1. PostgreSQL'den SQL ile veriyi çeker,
    2. Veriyi ön işler ve train/test olarak böler,
    3. 4 modeli eğitip test metriklerini hesaplar,
    4. Sonuçları model_runs tablosuna kaydeder,
    5. En iyi modeli aktif yapıp diske (.joblib) kaydeder.
    """
    print("[1/4] Eğitim verisi PostgreSQL'den SQL JOIN sorgusu ile çekiliyor...")
    raw_df, sql_fetch_ms = fetch_training_data_from_db()

    if raw_df.empty:
        raise RuntimeError(
            "Veritabanında etiketli kayıt bulunamadı! Önce scripts/seed_db.py çalıştırın."
        )

    df = clean_dataframe(raw_df)
    row_count = len(df)
    print(f"      -> {row_count} satır {sql_fetch_ms} ms içinde çekildi.")

    X = df[CATEGORICAL_FEATURES + NUMERIC_FEATURES]
    y = df[TARGET_COLUMN]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )

    print("[2/4] 4 makine öğrenmesi modeli eğitiliyor ve test ediliyor...")
    candidates = get_candidate_models()
    results = []

    for model_name, estimator in candidates.items():
        pipeline = Pipeline(
            steps=[
                ("preprocessor", build_preprocessor()),
                ("classifier", estimator),
            ]
        )

        train_start = time.perf_counter()
        pipeline.fit(X_train, y_train)
        train_duration_ms = round((time.perf_counter() - train_start) * 1000, 2)

        y_pred = pipeline.predict(X_test)
        y_prob = pipeline.predict_proba(X_test)[:, 1]

        cm = confusion_matrix(y_test, y_pred)

        metrics = {
            "model_name": model_name,
            "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
            "precision_score": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
            "recall_score": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
            "f1_score": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
            "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
            "sql_fetch_ms": sql_fetch_ms,
            "train_duration_ms": train_duration_ms,
            "row_count": row_count,
            "confusion_matrix": cm.tolist(),
        }

        results.append({"metrics": metrics, "pipeline": pipeline})

    # En iyi modeli ROC-AUC (eşitlikte F1-Score) değerine göre seç
    best_entry = max(
        results,
        key=lambda item: (item["metrics"]["roc_auc"], item["metrics"]["f1_score"]),
    )
    best_model_name = best_entry["metrics"]["model_name"]

    print("[3/4] Model metrikleri PostgreSQL 'model_runs' tablosuna kaydediliyor...")
    conn = get_connection()
    best_run_id = None
    saved_runs = []

    try:
        with conn:
            with conn.cursor() as cursor:
                # Önceki aktif modelleri pasife çek
                cursor.execute("UPDATE model_runs SET is_active = FALSE WHERE is_active = TRUE;")

                for item in results:
                    m = item["metrics"]
                    is_best = m["model_name"] == best_model_name
                    cursor.execute(
                        """
                        INSERT INTO model_runs (
                            model_name,
                            accuracy,
                            precision_score,
                            recall_score,
                            f1_score,
                            roc_auc,
                            sql_fetch_ms,
                            train_duration_ms,
                            row_count,
                            is_active
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING run_id, trained_at;
                        """,
                        (
                            m["model_name"],
                            m["accuracy"],
                            m["precision_score"],
                            m["recall_score"],
                            m["f1_score"],
                            m["roc_auc"],
                            m["sql_fetch_ms"],
                            m["train_duration_ms"],
                            m["row_count"],
                            is_best,
                        ),
                    )
                    run_id, trained_at = cursor.fetchone()
                    m["run_id"] = run_id
                    m["is_active"] = is_best
                    m["trained_at"] = trained_at.isoformat()
                    saved_runs.append(m)

                    if is_best:
                        best_run_id = run_id
    finally:
        conn.close()

    print("[4/4] En iyi model diske kaydediliyor...")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {
        "pipeline": best_entry["pipeline"],
        "run_id": best_run_id,
        "model_name": best_model_name,
        "metrics": best_entry["metrics"],
        "categorical_features": CATEGORICAL_FEATURES,
        "numeric_features": NUMERIC_FEATURES,
    }
    joblib.dump(artifact, ACTIVE_MODEL_PATH)

    # Terminale özet tablo yazdır
    print("\n" + "=" * 95)
    print(f"{'Model':<28} {'Acc':>7} {'Prec':>7} {'Rec':>7} {'F1':>7} {'AUC':>7} {'Süre(ms)':>10} {'Aktif':>7}")
    print("-" * 95)
    for r in saved_runs:
        active_flag = "EVET *" if r["is_active"] else "-"
        print(
            f"{r['model_name']:<28} "
            f"{r['accuracy']:>7.4f} "
            f"{r['precision_score']:>7.4f} "
            f"{r['recall_score']:>7.4f} "
            f"{r['f1_score']:>7.4f} "
            f"{r['roc_auc']:>7.4f} "
            f"{r['train_duration_ms']:>10.2f} "
            f"{active_flag:>7}"
        )
    print("=" * 95)
    print(f"Aktif Model: {best_model_name} (run_id={best_run_id})")
    print(f"Confusion Matrix ([[TN, FP], [FN, TP]]): {best_entry['metrics']['confusion_matrix']}")
    print(f"Kayıt Yolu : {ACTIVE_MODEL_PATH}\n")

    return {
        "sql_fetch_ms": sql_fetch_ms,
        "row_count": row_count,
        "best_model": best_entry["metrics"],
        "all_models": saved_runs,
    }


if __name__ == "__main__":
    train_and_evaluate_models()