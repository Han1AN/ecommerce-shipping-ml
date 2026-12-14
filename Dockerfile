# 1. Hafif ve güncel Python 3.11 taban imajı
FROM python:3.11-slim

# 2. Python loglarının anlık görünmesi ve .pyc dosyalarının oluşmaması için ortam ayarları
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 3. Konteyner içindeki çalışma dizini
WORKDIR /app

# 4. Docker layer caching (katman önbelleği) için önce bağımlılıkları kur
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir gunicorn

# 5. Proje kaynak kodlarını ve veri setini konteynere kopyala
COPY . .

# 6. Uygulamanın dinleyeceği port
EXPOSE 5000

# 7. Konteyner sağlık kontrolü (Healthcheck)
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/api/health')" || exit 1

# 8. Başlangıç komutu: DB kontrol -> otomatik seed/eğitim -> Gunicorn
CMD ["python", "scripts/docker_start.py"]