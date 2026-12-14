const els = {
    healthBadge: document.getElementById("healthBadge"),
    retrainBtn: document.getElementById("retrainBtn"),
    toast: document.getElementById("toast"),

    kpiTotalRecords: document.getElementById("kpiTotalRecords"),
    kpiDelayRate: document.getElementById("kpiDelayRate"),
    kpiModelName: document.getElementById("kpiModelName"),
    kpiSqlTime: document.getElementById("kpiSqlTime"),
    kpiModelAuc: document.getElementById("kpiModelAuc"),
    kpiModelAcc: document.getElementById("kpiModelAcc"),
    kpiTotalPredictions: document.getElementById("kpiTotalPredictions"),
    kpiRiskBreakdown: document.getElementById("kpiRiskBreakdown"),

    predictForm: document.getElementById("predictForm"),
    predictBtn: document.getElementById("predictBtn"),
    presetHighBtn: document.getElementById("presetHighBtn"),
    presetLowBtn: document.getElementById("presetLowBtn"),

    resultRiskBadge: document.getElementById("resultRiskBadge"),
    resultEmpty: document.getElementById("resultEmpty"),
    resultContent: document.getElementById("resultContent"),
    resultLabel: document.getElementById("resultLabel"),
    resultMeta: document.getElementById("resultMeta"),
    resultPercent: document.getElementById("resultPercent"),
    resultBar: document.getElementById("resultBar"),
    resultDbProof: document.getElementById("resultDbProof"),

    modeChart: document.getElementById("modeChart"),
    warehouseChart: document.getElementById("warehouseChart"),

    modelsTableBody: document.getElementById("modelsTableBody"),
    predictionsTableBody: document.getElementById("predictionsTableBody"),
    refreshModelsBtn: document.getElementById("refreshModelsBtn"),
    refreshPredsBtn: document.getElementById("refreshPredsBtn"),
};

function escapeHtml(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function showToast(message, type = "success") {
    els.toast.textContent = message;
    els.toast.className = `toast ${type === "error" ? "toast-error" : "toast-success"}`;
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
        els.toast.classList.add("hidden");
    }, 5000);
}

function formatDate(isoString) {
    if (!isoString) return "-";
    return new Date(isoString).toLocaleString("tr-TR");
}

function riskBadgeHtml(risk) {
    const level = String(risk || "").toUpperCase();
    if (level === "HIGH") return '<span class="badge badge-high">HIGH</span>';
    if (level === "MEDIUM") return '<span class="badge badge-medium">MEDIUM</span>';
    return '<span class="badge badge-low">LOW</span>';
}

function renderBarChart(container, items, labelKey) {
    if (!items || items.length === 0) {
        container.innerHTML = '<p class="muted">Veri yok.</p>';
        return;
    }
    container.innerHTML = items
        .map((item) => {
            const label = escapeHtml(item[labelKey]);
            const rate = Number(item.delay_rate || 0).toFixed(1);
            const total = Number(item.total || 0).toLocaleString("tr-TR");
            return `
        <div class="bar-item">
          <div class="bar-row-top">
            <span>${label} <span class="muted">(${total})</span></span>
            <span>%${rate}</span>
          </div>
          <div class="bar-bg">
            <div class="bar-fill" style="width: ${Math.min(100, Math.max(0, Number(rate)))}%"></div>
          </div>
        </div>
      `;
        })
        .join("");
}

async function fetchHealth() {
    try {
        const res = await fetch("/api/health");
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Sistem hatası");

        const modelTxt = data.active_model_file_ready ? "Model Hazır" : "Model Eğitilmemiş";
        els.healthBadge.className = "status-pill status-ok";
        els.healthBadge.innerHTML = `<span class="dot"></span> PostgreSQL Bağlı &bull; ${escapeHtml(modelTxt)}`;
    } catch (err) {
        els.healthBadge.className = "status-pill status-error";
        els.healthBadge.innerHTML = `<span class="dot"></span> Bağlantı Hatası`;
    }
}

async function fetchStats() {
    const res = await fetch("/api/stats");
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "İstatistikler alınamadı.");

    const hist = data.historical_summary;
    const pred = data.predictions_summary;
    const model = data.active_model;

    els.kpiTotalRecords.textContent = Number(hist.total_records).toLocaleString("tr-TR");
    els.kpiDelayRate.textContent = `Gecikme: %${hist.delay_rate_percent} (${hist.delayed_count.toLocaleString("tr-TR")} geciken)`;

    if (model) {
        els.kpiModelName.textContent = model.model_name;
        els.kpiSqlTime.textContent = `Run #${model.run_id} • SQL JOIN: ${model.sql_fetch_ms} ms`;
        els.kpiModelAuc.textContent = `AUC ${Number(model.roc_auc).toFixed(4)}`;
        els.kpiModelAcc.textContent = `Acc: %${(model.accuracy * 100).toFixed(2)} • Prec: %${(model.precision_score * 100).toFixed(2)}`;
    } else {
        els.kpiModelName.textContent = "Yok";
        els.kpiSqlTime.textContent = "Önce modelleri eğitin";
        els.kpiModelAuc.textContent = "-";
        els.kpiModelAcc.textContent = "-";
    }

    els.kpiTotalPredictions.textContent = Number(pred.total_predictions).toLocaleString("tr-TR");
    els.kpiRiskBreakdown.textContent = `Yüksek: ${pred.high_risk} • Orta: ${pred.medium_risk} • Düşük: ${pred.low_risk}`;

    renderBarChart(els.modeChart, data.delay_by_mode, "mode_of_shipment");
    renderBarChart(els.warehouseChart, data.delay_by_warehouse, "warehouse_block");
}

async function fetchModels() {
    const res = await fetch("/api/models?limit=12");
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Modeller alınamadı.");

    if (!data.models || data.models.length === 0) {
        els.modelsTableBody.innerHTML = '<tr><td colspan="10" class="table-empty">Henüz eğitilmiş model yok.</td></tr>';
        return;
    }

    els.modelsTableBody.innerHTML = data.models
        .map(
            (m) => `
      <tr>
        <td>#${escapeHtml(m.run_id)}</td>
        <td><strong>${escapeHtml(m.model_name)}</strong></td>
        <td>${Number(m.accuracy).toFixed(4)}</td>
        <td>${Number(m.precision_score).toFixed(4)}</td>
        <td>${Number(m.recall_score).toFixed(4)}</td>
        <td>${Number(m.f1_score).toFixed(4)}</td>
        <td><strong>${Number(m.roc_auc).toFixed(4)}</strong></td>
        <td>${Number(m.sql_fetch_ms).toFixed(2)}</td>
        <td>${Number(m.train_duration_ms).toFixed(2)}</td>
        <td>${m.is_active ? '<span class="badge badge-active">AKTİF</span>' : '<span class="badge badge-neutral">Pasif</span>'}</td>
      </tr>
    `
        )
        .join("");
}

async function fetchPredictions() {
    const res = await fetch("/api/predictions?limit=15");
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Tahmin geçmişi alınamadı.");

    if (!data.predictions || data.predictions.length === 0) {
        els.predictionsTableBody.innerHTML =
            '<tr><td colspan="10" class="table-empty">Henüz tahmin kaydı yok. Yukarıdan yeni bir tahmin oluşturun.</td></tr>';
        return;
    }

    els.predictionsTableBody.innerHTML = data.predictions
        .map(
            (p) => `
      <tr>
        <td>#${escapeHtml(p.prediction_id)}</td>
        <td>#${escapeHtml(p.shipment_id)}</td>
        <td>Blok ${escapeHtml(p.warehouse_block)} / ${escapeHtml(p.mode_of_shipment)}</td>
        <td>%${escapeHtml(p.discount_offered)} / ${Number(p.weight_in_gms).toLocaleString("tr-TR")} g</td>
        <td><strong>${escapeHtml(p.prediction_label)}</strong></td>
        <td>%${Number(p.delay_percentage).toFixed(2)}</td>
        <td>${riskBadgeHtml(p.risk_level)}</td>
        <td>${escapeHtml(p.model_name)}</td>
        <td>${escapeHtml(formatDate(p.predicted_at))}</td>
        <td>
          <button type="button" class="btn btn-danger-outline" data-delete-id="${escapeHtml(p.prediction_id)}">
            Sil
          </button>
        </td>
      </tr>
    `
        )
        .join("");
}

function renderPredictionResult(data) {
    els.resultEmpty.classList.add("hidden");
    els.resultContent.classList.remove("hidden");

    els.resultLabel.textContent = data.prediction_label;
    els.resultMeta.textContent = `Kullanılan Model: ${data.model_name} (Run #${data.run_id})`;
    els.resultPercent.textContent = `%${Number(data.delay_percentage).toFixed(2)}`;

    const risk = String(data.risk_level || "LOW").toUpperCase();
    els.resultRiskBadge.textContent = `${risk} RİSK`;
    els.resultRiskBadge.className = `badge ${risk === "HIGH" ? "badge-high" : risk === "MEDIUM" ? "badge-medium" : "badge-low"
        }`;

    els.resultBar.style.width = `${Math.min(100, Math.max(0, Number(data.delay_percentage)))}%`;
    els.resultBar.className = `progress-fill ${risk === "HIGH" ? "risk-high" : risk === "MEDIUM" ? "risk-medium" : "risk-low"
        }`;

    els.resultDbProof.textContent =
        `PostgreSQL'e kaydedildi -> prediction_id: #${data.prediction_id} | shipment_id: #${data.shipment_id} | Tarih: ${formatDate(data.predicted_at)}`;
}

function applyPreset(values) {
    Object.entries(values).forEach(([key, val]) => {
        const field = document.getElementById(key);
        if (field) field.value = val;
    });
}

async function refreshAll() {
    await Promise.all([fetchHealth(), fetchStats(), fetchModels(), fetchPredictions()]);
}

// Form Gönderimi (POST /api/predict)
els.predictForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!els.predictForm.reportValidity()) return;

    const formData = new FormData(els.predictForm);
    const payload = {
        warehouse_block: formData.get("warehouse_block"),
        mode_of_shipment: formData.get("mode_of_shipment"),
        product_importance: formData.get("product_importance"),
        gender: formData.get("gender"),
        customer_care_calls: Number(formData.get("customer_care_calls")),
        customer_rating: Number(formData.get("customer_rating")),
        cost_of_product: Number(formData.get("cost_of_product")),
        prior_purchases: Number(formData.get("prior_purchases")),
        discount_offered: Number(formData.get("discount_offered")),
        weight_in_gms: Number(formData.get("weight_in_gms")),
    };

    els.predictBtn.disabled = true;
    els.predictBtn.textContent = "Tahmin ediliyor ve DB'ye yazılıyor...";

    try {
        const res = await fetch("/api/predict", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Tahmin sırasında hata oluştu.");

        renderPredictionResult(data);
        showToast(`Tahmin tamamlandı ve PostgreSQL'e kaydedildi (prediction_id #${data.prediction_id}).`);
        await Promise.all([fetchStats(), fetchPredictions()]);
    } catch (err) {
        showToast(err.message, "error");
    } finally {
        els.predictBtn.disabled = false;
        els.predictBtn.textContent = "Tahmin Et ve PostgreSQL'e Kaydet";
    }
});

// Yeniden Eğitim (POST /api/train)
els.retrainBtn.addEventListener("click", async () => {
    els.retrainBtn.disabled = true;
    els.retrainBtn.textContent = "PostgreSQL verisiyle eğitiliyor...";

    try {
        const res = await fetch("/api/train", { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Model eğitimi başarısız oldu.");

        showToast(
            `4 model yeniden eğitildi! En iyi model: ${data.best_model.model_name} (ROC-AUC: ${data.best_model.roc_auc}, SQL: ${data.sql_fetch_ms} ms)`
        );
        await refreshAll();
    } catch (err) {
        showToast(err.message, "error");
    } finally {
        els.retrainBtn.disabled = false;
        els.retrainBtn.textContent = "Modelleri Yeniden Eğit";
    }
});

// Tahmin Silme (DELETE /api/predictions/:id)
els.predictionsTableBody.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-delete-id]");
    if (!btn) return;

    const id = btn.getAttribute("data-delete-id");
    if (!confirm(`#${id} numaralı tahmin kaydı PostgreSQL'den silinsin mi?`)) return;

    btn.disabled = true;
    try {
        const res = await fetch(`/api/predictions/${id}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Silme işlemi başarısız.");

        showToast(`Tahmin #${id} PostgreSQL'den silindi.`);
        await Promise.all([fetchStats(), fetchPredictions()]);
    } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
    }
});

// Hazır Demo Butonları
els.presetHighBtn.addEventListener("click", () => {
    applyPreset({
        warehouse_block: "D",
        mode_of_shipment: "Flight",
        product_importance: "low",
        gender: "F",
        customer_care_calls: 4,
        customer_rating: 2,
        cost_of_product: 195,
        prior_purchases: 3,
        discount_offered: 45,
        weight_in_gms: 1800,
    });
});

els.presetLowBtn.addEventListener("click", () => {
    applyPreset({
        warehouse_block: "A",
        mode_of_shipment: "Ship",
        product_importance: "high",
        gender: "M",
        customer_care_calls: 5,
        customer_rating: 4,
        cost_of_product: 260,
        prior_purchases: 6,
        discount_offered: 4,
        weight_in_gms: 4800,
    });
});

els.refreshModelsBtn.addEventListener("click", () => fetchModels());
els.refreshPredsBtn.addEventListener("click", () => fetchPredictions());

// Sayfa açılışında tüm verileri PostgreSQL API'den yükle
document.addEventListener("DOMContentLoaded", () => {
    refreshAll().catch((err) => showToast(err.message, "error"));
});