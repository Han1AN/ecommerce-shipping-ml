import sys
from pathlib import Path

import joblib
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import get_connection, get_lookup_maps
from ml.train import ACTIVE_MODEL_PATH, CATEGORICAL_FEATURES, NUMERIC_FEATURES

# Modeli her istekte diskten tekrar okumamak için basit bellek içi önbellek
_MODEL_CACHE = {"mtime": None, "artifact": None}

VALID_WAREHOUSES = {"A", "B", "C", "D", "F"}
VALID_MODES = {"Flight", "Ship", "Road"}
VALID_IMPORTANCES = {"low", "medium", "high"}
VALID_GENDERS = {"F", "M"}


def load_active_model():
    """Diske kaydedilmiş aktif modeli yükler (dosya güncellendiyse yeniden okur)."""
    if not ACTIVE_MODEL_PATH.exists():
        raise FileNotFoundError(
            "Aktif model bulunamadı! Önce 'python ml/train.py' veya POST /api/train çalıştırın."
        )

    current_mtime = ACTIVE_MODEL_PATH.stat().st_mtime
    if _MODEL_CACHE["artifact"] is None or _MODEL_CACHE["mtime"] != current_mtime:
        _MODEL_CACHE["artifact"] = joblib.load(ACTIVE_MODEL_PATH)
        _MODEL_CACHE["mtime"] = current_mtime

    return _MODEL_CACHE["artifact"]


def validate_and_normalize_payload(payload):
    """Kullanıcıdan veya API'den gelen kargo verisini doğrular ve standartlaştırır."""
    if not isinstance(payload, dict):
        raise ValueError("Geçersiz veri formatı: JSON nesnesi bekleniyor.")

    required_fields = CATEGORICAL_FEATURES + NUMERIC_FEATURES
    missing = [f for f in required_fields if f not in payload or payload[f] is None]
    if missing:
        raise ValueError(f"Eksik alan(lar): {', '.join(missing)}")

    warehouse_block = str(payload["warehouse_block"]).strip().upper()
    mode_of_shipment = str(payload["mode_of_shipment"]).strip().title()
    product_importance = str(payload["product_importance"]).strip().lower()
    gender = str(payload["gender"]).strip().upper()

    if warehouse_block not in VALID_WAREHOUSES:
        raise ValueError(f"warehouse_block şu değerlerden biri olmalı: {sorted(VALID_WAREHOUSES)}")
    if mode_of_shipment not in VALID_MODES:
        raise ValueError(f"mode_of_shipment şu değerlerden biri olmalı: {sorted(VALID_MODES)}")
    if product_importance not in VALID_IMPORTANCES:
        raise ValueError(f"product_importance şu değerlerden biri olmalı: {sorted(VALID_IMPORTANCES)}")
    if gender not in VALID_GENDERS:
        raise ValueError(f"gender şu değerlerden biri olmalı: {sorted(VALID_GENDERS)}")

    try:
        customer_care_calls = int(payload["customer_care_calls"])
        customer_rating = int(payload["customer_rating"])
        cost_of_product = float(payload["cost_of_product"])
        prior_purchases = int(payload["prior_purchases"])
        discount_offered = float(payload["discount_offered"])
        weight_in_gms = int(payload["weight_in_gms"])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Sayısal alanlarda geçersiz değer: {exc}") from exc

    if customer_care_calls < 0:
        raise ValueError("customer_care_calls 0'dan küçük olamaz.")
    if not (1 <= customer_rating <= 5):
        raise ValueError("customer_rating 1 ile 5 arasında olmalıdır.")
    if cost_of_product <= 0:
        raise ValueError("cost_of_product 0'dan büyük olmalıdır.")
    if prior_purchases < 0:
        raise ValueError("prior_purchases 0'dan küçük olamaz.")
    if discount_offered < 0:
        raise ValueError("discount_offered 0'dan küçük olamaz.")
    if weight_in_gms <= 0:
        raise ValueError("weight_in_gms 0'dan büyük olmalıdır.")

    return {
        "warehouse_block": warehouse_block,
        "mode_of_shipment": mode_of_shipment,
        "product_importance": product_importance,
        "gender": gender,
        "customer_care_calls": customer_care_calls,
        "customer_rating": customer_rating,
        "cost_of_product": cost_of_product,
        "prior_purchases": prior_purchases,
        "discount_offered": discount_offered,
        "weight_in_gms": weight_in_gms,
    }


def classify_risk(delay_probability):
    """Gecikme olasılığına göre risk seviyesi belirler."""
    if delay_probability >= 0.70:
        return "HIGH"
    if delay_probability >= 0.45:
        return "MEDIUM"
    return "LOW"


def predict_and_save(payload):
    """
    1. Girdiyi doğrular,
    2. Aktif ML modeli ile gecikme tahmini üretir,
    3. Yeni kargoyu 'shipments' tablosuna ve tahmin sonucunu 'predictions' tablosuna kaydeder.
    """
    clean_data = validate_and_normalize_payload(payload)
    artifact = load_active_model()

    pipeline = artifact["pipeline"]
    model_name = artifact["model_name"]
    run_id = artifact["run_id"]

    input_df = pd.DataFrame([clean_data])[CATEGORICAL_FEATURES + NUMERIC_FEATURES]
    predicted_delayed = int(pipeline.predict(input_df)[0])
    delay_probability = round(float(pipeline.predict_proba(input_df)[0][1]), 4)
    risk_level = classify_risk(delay_probability)

    conn = get_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                # Model run_id veritabanında aktif mi doğrula
                cursor.execute(
                    "SELECT run_id FROM model_runs WHERE run_id = %s;",
                    (run_id,),
                )
                if cursor.fetchone() is None:
                    raise RuntimeError(
                        "Kayıtlı modelin run_id bilgisi veritabanında yok. Lütfen modeli yeniden eğitin."
                    )

                warehouse_map, mode_map, importance_map = get_lookup_maps(cursor)

                # 1) Yeni kargoyu shipments tablosuna ekle (gerçek teslim sonucu henüz bilinmediği için is_delayed = NULL)
                cursor.execute(
                    """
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
                    VALUES (NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
                    RETURNING shipment_id;
                    """,
                    (
                        warehouse_map[clean_data["warehouse_block"]],
                        mode_map[clean_data["mode_of_shipment"]],
                        importance_map[clean_data["product_importance"]],
                        clean_data["customer_care_calls"],
                        clean_data["customer_rating"],
                        clean_data["cost_of_product"],
                        clean_data["prior_purchases"],
                        clean_data["gender"],
                        clean_data["discount_offered"],
                        clean_data["weight_in_gms"],
                    ),
                )
                shipment_id = cursor.fetchone()[0]

                # 2) Model tahmin sonucunu predictions tablosuna geri kaydet
                cursor.execute(
                    """
                    INSERT INTO predictions (
                        shipment_id,
                        run_id,
                        predicted_delayed,
                        delay_probability,
                        risk_level
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING prediction_id, predicted_at;
                    """,
                    (
                        shipment_id,
                        run_id,
                        predicted_delayed,
                        delay_probability,
                        risk_level,
                    ),
                )
                prediction_id, predicted_at = cursor.fetchone()
    finally:
        conn.close()

    return {
        "prediction_id": prediction_id,
        "shipment_id": shipment_id,
        "run_id": run_id,
        "model_name": model_name,
        "predicted_delayed": predicted_delayed,
        "prediction_label": "Gecikme Riski Var (Gecikti)" if predicted_delayed == 1 else "Zamanında Ulaşır",
        "delay_probability": delay_probability,
        "delay_percentage": round(delay_probability * 100, 2),
        "risk_level": risk_level,
        "predicted_at": predicted_at.isoformat(),
        "input": clean_data,
    }


if __name__ == "__main__":
    # İki örnek sipariş ile uçtan uca tahmin + DB kayıt testi
    sample_high_risk = {
        "warehouse_block": "D",
        "mode_of_shipment": "Flight",
        "product_importance": "low",
        "gender": "F",
        "customer_care_calls": 4,
        "customer_rating": 2,
        "cost_of_product": 195,
        "prior_purchases": 3,
        "discount_offered": 45,
        "weight_in_gms": 1800,
    }

    sample_low_risk = {
        "warehouse_block": "A",
        "mode_of_shipment": "Ship",
        "product_importance": "high",
        "gender": "M",
        "customer_care_calls": 5,
        "customer_rating": 4,
        "cost_of_product": 260,
        "prior_purchases": 6,
        "discount_offered": 4,
        "weight_in_gms": 4800,
    }

    print("--- Test 1 (Yüksek İndirimli Kargo) ---")
    print(predict_and_save(sample_high_risk))

    print("\n--- Test 2 (Düşük İndirimli / Ağır Kargo) ---")
    print(predict_and_save(sample_low_risk))