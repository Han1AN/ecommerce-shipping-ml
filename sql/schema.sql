-- ============================================================
-- E-Ticaret Kargo Gecikme Tahmini - PostgreSQL 3NF Şeması
-- ============================================================

-- 1. Depo Blokları (Lookup / Boyut Tablosu)
CREATE TABLE IF NOT EXISTS warehouses (
    warehouse_id SERIAL PRIMARY KEY,
    block_code VARCHAR(5) NOT NULL UNIQUE
);

-- 2. Taşıma Türleri (Lookup / Boyut Tablosu)
CREATE TABLE IF NOT EXISTS shipment_modes (
    mode_id SERIAL PRIMARY KEY,
    mode_name VARCHAR(20) NOT NULL UNIQUE
);

-- 3. Ürün Önem Dereceleri (Lookup / Boyut Tablosu)
CREATE TABLE IF NOT EXISTS product_importances (
    importance_id SERIAL PRIMARY KEY,
    level_name VARCHAR(20) NOT NULL UNIQUE,
    priority_rank SMALLINT NOT NULL CHECK (priority_rank BETWEEN 1 AND 3)
);

-- 4. Ana Kargo / Sipariş Tablosu (Fact Tablosu)
-- Not: is_delayed = 1 -> Gecikti (Not Reached on Time)
--      is_delayed = 0 -> Zamanında Ulaştı (Reached on Time)
--      is_delayed = NULL -> Yeni gelen, henüz teslim edilmemiş canlı sipariş
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id SERIAL PRIMARY KEY,
    original_id INT UNIQUE,
    warehouse_id INT NOT NULL REFERENCES warehouses(warehouse_id),
    mode_id INT NOT NULL REFERENCES shipment_modes(mode_id),
    importance_id INT NOT NULL REFERENCES product_importances(importance_id),
    customer_care_calls SMALLINT NOT NULL CHECK (customer_care_calls >= 0),
    customer_rating SMALLINT NOT NULL CHECK (customer_rating BETWEEN 1 AND 5),
    cost_of_product NUMERIC(10, 2) NOT NULL CHECK (cost_of_product > 0),
    prior_purchases SMALLINT NOT NULL CHECK (prior_purchases >= 0),
    gender CHAR(1) NOT NULL CHECK (gender IN ('F', 'M')),
    discount_offered NUMERIC(5, 2) NOT NULL CHECK (discount_offered >= 0),
    weight_in_gms INT NOT NULL CHECK (weight_in_gms > 0),
    is_delayed SMALLINT CHECK (is_delayed IN (0, 1)),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 5. Makine Öğrenmesi Eğitim Koşuları ve Metrikleri
CREATE TABLE IF NOT EXISTS model_runs (
    run_id SERIAL PRIMARY KEY,
    model_name VARCHAR(50) NOT NULL,
    accuracy NUMERIC(6, 4) NOT NULL,
    precision_score NUMERIC(6, 4) NOT NULL,
    recall_score NUMERIC(6, 4) NOT NULL,
    f1_score NUMERIC(6, 4) NOT NULL,
    roc_auc NUMERIC(6, 4) NOT NULL,
    sql_fetch_ms NUMERIC(10, 2) NOT NULL,
    train_duration_ms NUMERIC(10, 2) NOT NULL,
    row_count INT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    trained_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 6. Model Tahmin Çıktıları (DB <-> ML İki Yönlü Veri Akışı)
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id SERIAL PRIMARY KEY,
    shipment_id INT NOT NULL REFERENCES shipments(shipment_id) ON DELETE CASCADE,
    run_id INT NOT NULL REFERENCES model_runs(run_id),
    predicted_delayed SMALLINT NOT NULL CHECK (predicted_delayed IN (0, 1)),
    delay_probability NUMERIC(6, 4) NOT NULL CHECK (delay_probability BETWEEN 0 AND 1),
    risk_level VARCHAR(15) NOT NULL CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH')),
    predicted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- Performans İndeksleri (B-Tree)
-- ============================================================

-- JOIN sorgularını hızlandırmak için Foreign Key indeksleri
CREATE INDEX IF NOT EXISTS idx_shipments_warehouse_id ON shipments(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_shipments_mode_id ON shipments(mode_id);
CREATE INDEX IF NOT EXISTS idx_shipments_importance_id ON shipments(importance_id);

-- ML eğitimi sırasında sadece etiketli kayıtları (is_delayed IS NOT NULL) hızlı çekmek için
CREATE INDEX IF NOT EXISTS idx_shipments_is_delayed ON shipments(is_delayed);

-- Tahmin geçmişi sorgularını ve aktif model kontrolünü hızlandırmak için
CREATE INDEX IF NOT EXISTS idx_predictions_shipment_id ON predictions(shipment_id);
CREATE INDEX IF NOT EXISTS idx_predictions_predicted_at ON predictions(predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_model_runs_is_active ON model_runs(is_active);