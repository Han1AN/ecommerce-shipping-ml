# E-Ticaret Kargo Gecikme Tahmini (PostgreSQL + Makine Öğrenmesi + Flask + Docker)

Bu proje, ilişkisel bir veritabanı (**PostgreSQL - 3NF**) ile **Makine Öğrenmesi (scikit-learn)** modellerinin **iki yönlü veri akışı** ile uçtan uca entegrasyonunu gösteren tam kapsamlı bir web uygulamasıdır.

- Veriler CSV'den doğrudan okunmaz; **PostgreSQL** üzerindeki normalize edilmiş tablolardan **SQL `INNER JOIN`** sorgusuyla çekilir.
- 4 farklı sınıflandırma modeli (`LogisticRegression`, `KNeighborsClassifier`, `RandomForestClassifier`, `GradientBoostingClassifier`) eğitilerek performans metrikleri ve sorgu süreleri `model_runs` tablosuna kaydedilir.
- Web arayüzü, Swagger UI veya Postman üzerinden gönderilen yeni kargo siparişleri aktif ML modeliyle tahmin edilir; hem sipariş hem de gecikme riski sonucu `shipments` ve `predictions` tablolarına geri yazılır.

## Mimari ve İş Akışı Diyagramı

![Sistem Mimarisi ve İş Akışı](docs/architecture-workflow.png)

## Teknoloji Yığını

- **Veritabanı:** PostgreSQL 16 (3NF normalizasyonlu 6 tablo, Foreign Key & CHECK kısıtlamaları, 7 B-Tree indeks)
- **Backend & API:** Python 3.11, Flask, Flasgger (Swagger UI), Flask-CORS, Gunicorn
- **Makine Öğrenmesi:** scikit-learn (`Pipeline`, `ColumnTransformer`, `StandardScaler`, `OneHotEncoder`), pandas, joblib
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (`Fetch API`)
- **Konteynerleştirme:** Docker (`Dockerfile`) & Docker Compose (`docker-compose.yml`)
- **API Testi:** Swagger UI (`/apidocs/`) & Postman

## Model Performans Sonuçları (PostgreSQL SQL Çekme Süresi: 67.11 ms)

| Model | Accuracy | Precision | Recall | F1-Score | ROC-AUC | Eğitim (ms) | Durum |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| LogisticRegression | 0.6373 | 0.7065 | 0.6710 | 0.6883 | 0.7173 | 23.32 | Pasif |
| KNeighborsClassifier | 0.6509 | 0.7343 | 0.6504 | 0.6898 | 0.7222 | 9.02 | Pasif |
| RandomForestClassifier | 0.6805 | 0.9248 | 0.5057 | 0.6539 | 0.7410 | 333.30 | Pasif |
| **GradientBoostingClassifier** | **0.6768** | **0.9263** | **0.4981** | **0.6478** | **0.7507** | **1101.97** | **AKTİF** |

## Docker ile Hızlı Kurulum (Önerilen)

Tek komutla PostgreSQL veritabanı, 10.999 kaydın yüklenmesi, 4 ML modelinin eğitimi ve Web/API sunucusu otomatik ayağa kalkar:

```bash
git clone https://github.com/KULLANICI_ADIN/ecommerce-shipping-ml-postgres.git
cd ecommerce-shipping-ml-postgres
docker compose up --build
```

Kurulum tamamlandıktan sonra:
- **Web Arayüzü (Frontend):** `http://localhost:5000/`
- **Swagger UI (API Dokümantasyonu):** `http://localhost:5000/apidocs/`
- **Sağlık Kontrolü:** `http://localhost:5000/api/health`
- **PostgreSQL (Docker Host Portu):** `localhost:5433`

Durdurmak için:
```bash
docker compose down
```

## Lokal Kurulum (Docker Olmadan)

```bash
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# .env dosyasındaki DB_PASSWORD alanını güncelleyin ve PostgreSQL'de ecommerce_shipping DB oluşturun
python scripts/seed_db.py
python ml/train.py
python app.py
```

## Temel REST API Endpoint'leri

- `GET /api/health` – Sistem, DB ve model durum kontrolü
- `GET /api/stats` – Dashboard istatistikleri ve dağılımlar
- `GET /api/models` – `model_runs` tablosundaki eğitim geçmişi
- `POST /api/train` – PostgreSQL verisiyle 4 modeli yeniden eğitir
- `POST /api/predict` – Yeni kargo için gecikme tahmini üretir ve DB'ye kaydeder
- `GET /api/predictions` – Veritabanındaki son tahminleri listeler
- `DELETE /api/predictions/<id>` – Belirtilen tahmin kaydını siler
- `GET /api/shipments` – Filtreli ve sayfalı kargo kayıtlarını döner