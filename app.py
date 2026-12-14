import os
from pathlib import Path

from flasgger import Swagger
from flask import Flask, jsonify, render_template, request
from flask_cors import CORS

from db import get_connection
from ml.predict import predict_and_save
from ml.train import ACTIVE_MODEL_PATH, train_and_evaluate_models

BASE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
CORS(app)

swagger_template = {
    "swagger": "2.0",
    "info": {
        "title": "E-Ticaret Kargo Gecikme Tahmini API",
        "description": (
            "PostgreSQL veritabanı ve Makine Öğrenmesi (scikit-learn) entegrasyonu ile "
            "iki yönlü veri akışı sunan REST API. "
            "Veriler PostgreSQL'den SQL JOIN ile çekilir, model eğitilir ve tahminler tekrar veritabanına kaydedilir."
        ),
        "version": "1.0.0",
    },
    "tags": [
        {"name": "Sistem", "description": "Sağlık kontrolü ve genel istatistikler"},
        {"name": "Makine Öğrenmesi", "description": "Model eğitimi ve performans metrikleri"},
        {"name": "Tahminler", "description": "Yeni kargo gecikme tahmini oluşturma, listeleme ve silme"},
        {"name": "Kargo Verileri", "description": "PostgreSQL üzerindeki kargo kayıtlarını sorgulama"},
    ],
}

swagger = Swagger(app, template=swagger_template)


@app.route("/", methods=["GET"])
def home():
    """Frontend hazırsa web arayüzünü, henüz hazır değilse API bilgi JSON'ını döner."""
    index_file = BASE_DIR / "templates" / "index.html"
    if index_file.exists():
        return render_template("index.html")
    return jsonify(
        {
            "message": "E-Ticaret Kargo Gecikme Tahmini API çalışıyor!",
            "swagger_ui": "http://localhost:5000/apidocs/",
            "endpoints": [
                "GET /api/health",
                "GET /api/stats",
                "GET /api/models",
                "POST /api/train",
                "POST /api/predict",
                "GET /api/predictions",
                "GET /api/predictions/<prediction_id>",
                "DELETE /api/predictions/<prediction_id>",
                "GET /api/shipments",
            ],
        }
    )


@app.route("/api/health", methods=["GET"])
def health_check():
    """
    Sistem, PostgreSQL bağlantısı ve aktif ML modeli durum kontrolü
    ---
    tags:
      - Sistem
    responses:
      200:
        description: Sistem sağlıklı ve veritabanına bağlı
      500:
        description: Veritabanı bağlantı hatası
    """
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM shipments;")
                total_shipments = cursor.fetchone()[0]
                cursor.execute("SELECT COUNT(*) FROM predictions;")
                total_predictions = cursor.fetchone()[0]
        finally:
            conn.close()

        return jsonify(
            {
                "status": "ok",
                "database": "connected",
                "total_shipments": total_shipments,
                "total_predictions": total_predictions,
                "active_model_file_ready": ACTIVE_MODEL_PATH.exists(),
            }
        ), 200
    except Exception as exc:
        return jsonify({"status": "error", "detail": str(exc)}), 500


@app.route("/api/stats", methods=["GET"])
def get_stats():
    """
    Dashboard için veritabanı ve aktif model özet istatistiklerini getirir
    ---
    tags:
      - Sistem
    responses:
      200:
        description: Kargo gecikme oranları, taşıma/depo dağılımı ve aktif model metrikleri
    """
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            # 1. Geçmiş etiketli verilerin özeti
            cursor.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN is_delayed = 1 THEN 1 ELSE 0 END), 0) AS delayed,
                    COALESCE(SUM(CASE WHEN is_delayed = 0 THEN 1 ELSE 0 END), 0) AS on_time
                FROM shipments
                WHERE is_delayed IS NOT NULL;
                """
            )
            total_hist, delayed_cnt, on_time_cnt = cursor.fetchone()
            delay_rate = round((delayed_cnt / total_hist) * 100, 2) if total_hist else 0.0

            # 2. Canlı tahminlerin risk dağılımı
            cursor.execute(
                """
                SELECT risk_level, COUNT(*)
                FROM predictions
                GROUP BY risk_level;
                """
            )
            risk_rows = dict(cursor.fetchall())
            total_preds = sum(risk_rows.values())

            # 3. Taşıma türüne göre gecikme oranı
            cursor.execute(
                """
                SELECT
                    m.mode_name,
                    COUNT(*) AS total,
                    ROUND(AVG(s.is_delayed) * 100, 2) AS delay_rate
                FROM shipments s
                INNER JOIN shipment_modes m ON s.mode_id = m.mode_id
                WHERE s.is_delayed IS NOT NULL
                GROUP BY m.mode_name
                ORDER BY m.mode_name;
                """
            )
            by_mode = [
                {
                    "mode_of_shipment": row[0],
                    "total": int(row[1]),
                    "delay_rate": float(row[2]) if row[2] is not None else 0.0,
                }
                for row in cursor.fetchall()
            ]

            # 4. Depo bloğuna göre gecikme oranı
            cursor.execute(
                """
                SELECT
                    w.block_code,
                    COUNT(*) AS total,
                    ROUND(AVG(s.is_delayed) * 100, 2) AS delay_rate
                FROM shipments s
                INNER JOIN warehouses w ON s.warehouse_id = w.warehouse_id
                WHERE s.is_delayed IS NOT NULL
                GROUP BY w.block_code
                ORDER BY w.block_code;
                """
            )
            by_warehouse = [
                {
                    "warehouse_block": row[0],
                    "total": int(row[1]),
                    "delay_rate": float(row[2]) if row[2] is not None else 0.0,
                }
                for row in cursor.fetchall()
            ]

            # 5. Aktif model bilgileri
            cursor.execute(
                """
                SELECT
                    run_id, model_name, accuracy, precision_score, recall_score,
                    f1_score, roc_auc, sql_fetch_ms, train_duration_ms, row_count, trained_at
                FROM model_runs
                WHERE is_active = TRUE
                ORDER BY trained_at DESC
                LIMIT 1;
                """
            )
            active_row = cursor.fetchone()
            active_model = None
            if active_row:
                active_model = {
                    "run_id": active_row[0],
                    "model_name": active_row[1],
                    "accuracy": float(active_row[2]),
                    "precision_score": float(active_row[3]),
                    "recall_score": float(active_row[4]),
                    "f1_score": float(active_row[5]),
                    "roc_auc": float(active_row[6]),
                    "sql_fetch_ms": float(active_row[7]),
                    "train_duration_ms": float(active_row[8]),
                    "row_count": int(active_row[9]),
                    "trained_at": active_row[10].isoformat(),
                }

        return jsonify(
            {
                "historical_summary": {
                    "total_records": int(total_hist),
                    "delayed_count": int(delayed_cnt),
                    "on_time_count": int(on_time_cnt),
                    "delay_rate_percent": delay_rate,
                },
                "predictions_summary": {
                    "total_predictions": int(total_preds),
                    "high_risk": int(risk_rows.get("HIGH", 0)),
                    "medium_risk": int(risk_rows.get("MEDIUM", 0)),
                    "low_risk": int(risk_rows.get("LOW", 0)),
                },
                "delay_by_mode": by_mode,
                "delay_by_warehouse": by_warehouse,
                "active_model": active_model,
            }
        ), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/api/models", methods=["GET"])
def list_models():
    """
    PostgreSQL model_runs tablosundaki tüm model eğitim metriklerini listeler
    ---
    tags:
      - Makine Öğrenmesi
    parameters:
      - name: limit
        in: query
        type: integer
        default: 20
        description: Getirilecek en son eğitim koşusu sayısı
    responses:
      200:
        description: Model eğitim geçmişi ve performans metrikleri
    """
    limit = min(max(request.args.get("limit", default=20, type=int), 1), 100)
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    run_id, model_name, accuracy, precision_score, recall_score,
                    f1_score, roc_auc, sql_fetch_ms, train_duration_ms,
                    row_count, is_active, trained_at
                FROM model_runs
                ORDER BY run_id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            rows = cursor.fetchall()

        models = [
            {
                "run_id": r[0],
                "model_name": r[1],
                "accuracy": float(r[2]),
                "precision_score": float(r[3]),
                "recall_score": float(r[4]),
                "f1_score": float(r[5]),
                "roc_auc": float(r[6]),
                "sql_fetch_ms": float(r[7]),
                "train_duration_ms": float(r[8]),
                "row_count": int(r[9]),
                "is_active": bool(r[10]),
                "trained_at": r[11].isoformat(),
            }
            for r in rows
        ]
        return jsonify({"count": len(models), "models": models}), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/api/train", methods=["POST"])
def trigger_training():
    """
    PostgreSQL verisini SQL ile çekerek 4 ML modelini yeniden eğitir ve sonuçları kaydeder
    ---
    tags:
      - Makine Öğrenmesi
    responses:
      200:
        description: Eğitim tamamlandı, metrikler model_runs tablosuna kaydedildi
      500:
        description: Eğitim sırasında hata oluştu
    """
    try:
        result = train_and_evaluate_models()
        return jsonify({"message": "Modeller başarıyla eğitildi ve kaydedildi.", **result}), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/predict", methods=["POST"])
def create_prediction():
    """
    Yeni kargo bilgisi için gecikme tahmini yapar, kargoyu ve sonucu PostgreSQL'e kaydeder
    ---
    tags:
      - Tahminler
    consumes:
      - application/json
    parameters:
      - in: body
        name: body
        required: true
        description: Tahmin yapılacak kargo özellikleri
        schema:
          type: object
          required:
            - warehouse_block
            - mode_of_shipment
            - product_importance
            - gender
            - customer_care_calls
            - customer_rating
            - cost_of_product
            - prior_purchases
            - discount_offered
            - weight_in_gms
          properties:
            warehouse_block:
              type: string
              enum: ["A", "B", "C", "D", "F"]
              example: "D"
            mode_of_shipment:
              type: string
              enum: ["Flight", "Ship", "Road"]
              example: "Flight"
            product_importance:
              type: string
              enum: ["low", "medium", "high"]
              example: "low"
            gender:
              type: string
              enum: ["F", "M"]
              example: "F"
            customer_care_calls:
              type: integer
              example: 4
            customer_rating:
              type: integer
              example: 2
            cost_of_product:
              type: number
              example: 210
            prior_purchases:
              type: integer
              example: 3
            discount_offered:
              type: number
              example: 35
            weight_in_gms:
              type: integer
              example: 2200
    responses:
      201:
        description: Tahmin üretildi ve PostgreSQL'e kaydedildi
      400:
        description: Eksik veya geçersiz girdi
      503:
        description: Aktif eğitilmiş model bulunamadı
    """
    payload = request.get_json(silent=True)
    try:
        result = predict_and_save(payload)
        return jsonify(result), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/predictions", methods=["GET"])
def list_predictions():
    """
    PostgreSQL predictions tablosuna kaydedilmiş son tahminleri listeler
    ---
    tags:
      - Tahminler
    parameters:
      - name: limit
        in: query
        type: integer
        default: 20
        description: En son kaç tahmin kaydının getirileceği (1-100)
    responses:
      200:
        description: Veritabanından çekilen tahmin geçmişi
    """
    limit = min(max(request.args.get("limit", default=20, type=int), 1), 100)
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    pr.prediction_id,
                    pr.shipment_id,
                    pr.run_id,
                    mr.model_name,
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
                    pr.predicted_delayed,
                    pr.delay_probability,
                    pr.risk_level,
                    pr.predicted_at
                FROM predictions pr
                INNER JOIN shipments s ON pr.shipment_id = s.shipment_id
                INNER JOIN model_runs mr ON pr.run_id = mr.run_id
                INNER JOIN warehouses w ON s.warehouse_id = w.warehouse_id
                INNER JOIN shipment_modes m ON s.mode_id = m.mode_id
                INNER JOIN product_importances p ON s.importance_id = p.importance_id
                ORDER BY pr.predicted_at DESC
                LIMIT %s;
                """,
                (limit,),
            )
            rows = cursor.fetchall()

        items = [
            {
                "prediction_id": r[0],
                "shipment_id": r[1],
                "run_id": r[2],
                "model_name": r[3],
                "warehouse_block": r[4],
                "mode_of_shipment": r[5],
                "product_importance": r[6],
                "gender": r[7],
                "customer_care_calls": int(r[8]),
                "customer_rating": int(r[9]),
                "cost_of_product": float(r[10]),
                "prior_purchases": int(r[11]),
                "discount_offered": float(r[12]),
                "weight_in_gms": int(r[13]),
                "predicted_delayed": int(r[14]),
                "prediction_label": (
                    "Gecikme Riski Var (Gecikti)" if int(r[14]) == 1 else "Zamanında Ulaşır"
                ),
                "delay_probability": float(r[15]),
                "delay_percentage": round(float(r[15]) * 100, 2),
                "risk_level": r[16],
                "predicted_at": r[17].isoformat(),
            }
            for r in rows
        ]
        return jsonify({"count": len(items), "predictions": items}), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/api/predictions/<int:prediction_id>", methods=["GET"])
def get_prediction_by_id(prediction_id):
    """
    Tek bir tahmin kaydının detayını ID ile getirir
    ---
    tags:
      - Tahminler
    parameters:
      - name: prediction_id
        in: path
        type: integer
        required: true
        description: Tahmin ID numarası
    responses:
      200:
        description: Tahmin detayı bulundu
      404:
        description: Kayıt bulunamadı
    """
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    pr.prediction_id, pr.shipment_id, pr.run_id, mr.model_name,
                    w.block_code, m.mode_name, p.level_name,
                    s.gender, s.customer_care_calls, s.customer_rating,
                    s.cost_of_product, s.prior_purchases, s.discount_offered,
                    s.weight_in_gms, pr.predicted_delayed, pr.delay_probability,
                    pr.risk_level, pr.predicted_at
                FROM predictions pr
                INNER JOIN shipments s ON pr.shipment_id = s.shipment_id
                INNER JOIN model_runs mr ON pr.run_id = mr.run_id
                INNER JOIN warehouses w ON s.warehouse_id = w.warehouse_id
                INNER JOIN shipment_modes m ON s.mode_id = m.mode_id
                INNER JOIN product_importances p ON s.importance_id = p.importance_id
                WHERE pr.prediction_id = %s;
                """,
                (prediction_id,),
            )
            r = cursor.fetchone()

        if not r:
            return jsonify({"error": f"prediction_id={prediction_id} bulunamadı."}), 404

        return jsonify(
            {
                "prediction_id": r[0],
                "shipment_id": r[1],
                "run_id": r[2],
                "model_name": r[3],
                "warehouse_block": r[4],
                "mode_of_shipment": r[5],
                "product_importance": r[6],
                "gender": r[7],
                "customer_care_calls": int(r[8]),
                "customer_rating": int(r[9]),
                "cost_of_product": float(r[10]),
                "prior_purchases": int(r[11]),
                "discount_offered": float(r[12]),
                "weight_in_gms": int(r[13]),
                "predicted_delayed": int(r[14]),
                "delay_probability": float(r[15]),
                "delay_percentage": round(float(r[15]) * 100, 2),
                "risk_level": r[16],
                "predicted_at": r[17].isoformat(),
            }
        ), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/api/predictions/<int:prediction_id>", methods=["DELETE"])
def delete_prediction(prediction_id):
    """
    Belirtilen tahmin kaydını veritabanından siler
    ---
    tags:
      - Tahminler
    parameters:
      - name: prediction_id
        in: path
        type: integer
        required: true
        description: Silinecek tahminin ID numarası
    responses:
      200:
        description: Tahmin kaydı başarıyla silindi
      404:
        description: Silinecek kayıt bulunamadı
    """
    conn = get_connection()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM predictions WHERE prediction_id = %s RETURNING shipment_id;",
                    (prediction_id,),
                )
                row = cursor.fetchone()
                if not row:
                    return jsonify({"error": f"prediction_id={prediction_id} bulunamadı."}), 404

                shipment_id = row[0]
                # Canlı tahminle oluşturulmuş sahipsiz sipariş satırını da temizle
                cursor.execute(
                    """
                    DELETE FROM shipments
                    WHERE shipment_id = %s AND original_id IS NULL AND is_delayed IS NULL;
                    """,
                    (shipment_id,),
                )

        return jsonify(
            {
                "message": "Tahmin kaydı veritabanından silindi.",
                "deleted_prediction_id": prediction_id,
            }
        ), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


@app.route("/api/shipments", methods=["GET"])
def list_shipments():
    """
    PostgreSQL shipments tablosundaki kargo kayıtlarını filtreli ve sayfalı listeler
    ---
    tags:
      - Kargo Verileri
    parameters:
      - name: limit
        in: query
        type: integer
        default: 20
        description: Sayfa başına kayıt sayısı (1-100)
      - name: offset
        in: query
        type: integer
        default: 0
        description: Atlanacak kayıt sayısı
      - name: warehouse
        in: query
        type: string
        enum: ["A", "B", "C", "D", "F"]
        description: Depo bloğu filtresi (opsiyonel)
      - name: mode
        in: query
        type: string
        enum: ["Flight", "Ship", "Road"]
        description: Taşıma türü filtresi (opsiyonel)
    responses:
      200:
        description: Kargo listesi
    """
    limit = min(max(request.args.get("limit", default=20, type=int), 1), 100)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    warehouse = request.args.get("warehouse", type=str)
    mode = request.args.get("mode", type=str)

    conditions = []
    params = []

    if warehouse:
        conditions.append("w.block_code = %s")
        params.append(warehouse.strip().upper())
    if mode:
        conditions.append("m.mode_name = %s")
        params.append(mode.strip().title())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    query = f"""
        SELECT
            s.shipment_id,
            s.original_id,
            w.block_code,
            m.mode_name,
            p.level_name,
            s.customer_care_calls,
            s.customer_rating,
            s.cost_of_product,
            s.prior_purchases,
            s.gender,
            s.discount_offered,
            s.weight_in_gms,
            s.is_delayed,
            s.created_at
        FROM shipments s
        INNER JOIN warehouses w ON s.warehouse_id = w.warehouse_id
        INNER JOIN shipment_modes m ON s.mode_id = m.mode_id
        INNER JOIN product_importances p ON s.importance_id = p.importance_id
        {where_clause}
        ORDER BY s.shipment_id DESC
        LIMIT %s OFFSET %s;
    """
    params.extend([limit, offset])

    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()

        shipments = [
            {
                "shipment_id": r[0],
                "original_id": r[1],
                "warehouse_block": r[2],
                "mode_of_shipment": r[3],
                "product_importance": r[4],
                "customer_care_calls": int(r[5]),
                "customer_rating": int(r[6]),
                "cost_of_product": float(r[7]),
                "prior_purchases": int(r[8]),
                "gender": r[9],
                "discount_offered": float(r[10]),
                "weight_in_gms": int(r[11]),
                "is_delayed": int(r[12]) if r[12] is not None else None,
                "created_at": r[13].isoformat(),
            }
            for r in rows
        ]
        return jsonify({"count": len(shipments), "shipments": shipments}), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        conn.close()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug_mode)