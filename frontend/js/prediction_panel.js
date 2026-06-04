const PredictionPanel = (function() {
    const API_BASE = 'http://localhost:8000/api';
    let currentFurnace = null;

    function setLocationDropdown() {
        const select = document.getElementById('predLocationSelect');
        if (!select) return;
        select.innerHTML = [
            {value: 'shaft', label: '炉身'},
            {value: 'hearth', label: '炉缸'},
            {value: 'tuyere', label: '风口'},
            {value: 'taphole', label: '出铁口'}
        ].map(o => `<option value="${o.value}">${o.label}</option>`).join('');
    }

    async function loadTemperaturePrediction(furnaceId) {
        if (!furnaceId) return;
        currentFurnace = furnaceId;

        const location = document.getElementById('predLocationSelect')?.value || 'shaft';
        const forecastMin = parseInt(document.getElementById('predForecastMin')?.value) || 60;

        try {
            const resp = await fetch(
                `${API_BASE}/furnace/${furnaceId}/temperature-prediction?location=${location}&forecast_minutes=${forecastMin}`
            );
            const data = await resp.json();
            renderTemperaturePrediction(data);
        } catch (e) {
            console.error('[PredictionPanel] Temperature prediction error:', e);
        }
    }

    async function loadQualityPrediction(furnaceId) {
        if (!furnaceId) return;

        try {
            const resp = await fetch(`${API_BASE}/furnace/${furnaceId}/quality-prediction`);
            const data = await resp.json();
            renderQualityPrediction(data);
        } catch (e) {
            console.error('[PredictionPanel] Quality prediction error:', e);
        }
    }

    function renderTemperaturePrediction(data) {
        const container = document.getElementById('tempPredResult');
        if (!container) return;

        if (data.status === 'insufficient_data' || data.status === 'error') {
            container.innerHTML = `<div class="pred-message">${data.message || '数据不足，无法预测'}</div>`;
            return;
        }

        const trendIcon = data.trend_direction === '上升' ? '📈' :
                          data.trend_direction === '下降' ? '📉' : '➡️';

        let html = `
            <div class="pred-summary">
                <div class="pred-stat">
                    <span class="pred-label">当前水平</span>
                    <span class="pred-value">${data.current_level?.toFixed(1) || '--'}℃</span>
                </div>
                <div class="pred-stat">
                    <span class="pred-label">趋势</span>
                    <span class="pred-value">${trendIcon} ${data.trend_direction || '--'}</span>
                </div>
                <div class="pred-stat">
                    <span class="pred-label">趋势速率</span>
                    <span class="pred-value">${data.current_trend?.toFixed(3) || '--'}℃/步</span>
                </div>
            </div>
            <canvas id="tempPredCanvas" width="380" height="180"></canvas>
        `;

        if (data.alerts && data.alerts.length > 0) {
            html += `<div class="pred-alerts-title">⚠️ 预警提示</div>`;
            html += data.alerts.map(a => `
                <div class="pred-alert pred-alert-${a.severity}">
                    ${a.message}
                </div>
            `).join('');
        }

        container.innerHTML = html;

        if (data.predictions && data.predictions.length > 0) {
            drawPredictionChart(data);
        }
    }

    function drawPredictionChart(data) {
        const canvas = document.getElementById('tempPredCanvas');
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const predictions = data.predictions;
        const values = predictions.map(p => p.predicted_value);
        const uppers = predictions.map(p => p.confidence_upper);
        const lowers = predictions.map(p => p.confidence_lower);

        const allVals = [...values, ...uppers, ...lowers];
        const minVal = Math.min(...allVals) * 0.99;
        const maxVal = Math.max(...allVals) * 1.01;
        const range = maxVal - minVal || 1;

        const padLeft = 50;
        const padRight = 10;
        const padTop = 10;
        const padBottom = 30;
        const chartW = canvas.width - padLeft - padRight;
        const chartH = canvas.height - padTop - padBottom;

        ctx.fillStyle = 'rgba(39, 174, 96, 0.1)';
        const normalMin = 1500;
        const normalMax = 1600;
        if (normalMin >= minVal && normalMax <= maxVal) {
            const y1 = padTop + chartH - ((normalMax - minVal) / range) * chartH;
            const y2 = padTop + chartH - ((normalMin - minVal) / range) * chartH;
            ctx.fillRect(padLeft, Math.min(y1, y2), chartW, Math.abs(y2 - y1));
        }

        ctx.fillStyle = 'rgba(0, 150, 255, 0.1)';
        ctx.beginPath();
        for (let i = 0; i < predictions.length; i++) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const yU = padTop + chartH - ((uppers[i] - minVal) / range) * chartH;
            const yL = padTop + chartH - ((lowers[i] - minVal) / range) * chartH;
            if (i === 0) { ctx.moveTo(x, yU); }
            else { ctx.lineTo(x, yU); }
        }
        for (let i = predictions.length - 1; i >= 0; i--) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const yL = padTop + chartH - ((lowers[i] - minVal) / range) * chartH;
            ctx.lineTo(x, yL);
        }
        ctx.closePath();
        ctx.fill();

        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = '#e74c3c';
        ctx.lineWidth = 2;
        ctx.beginPath();
        predictions.forEach((p, i) => {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const y = padTop + chartH - ((p.predicted_value - minVal) / range) * chartH;
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        });
        ctx.stroke();
        ctx.setLineDash([]);

        predictions.forEach((p, i) => {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const y = padTop + chartH - ((p.predicted_value - minVal) / range) * chartH;
            const deviation = p.deviation_pct || 0;
            ctx.beginPath();
            ctx.arc(x, y, 4, 0, Math.PI * 2);
            ctx.fillStyle = deviation > 20 ? '#e74c3c' : deviation > 10 ? '#f1c40f' : '#3498db';
            ctx.fill();
        });

        ctx.strokeStyle = '#555';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft, padTop);
        ctx.lineTo(padLeft, padTop + chartH);
        ctx.lineTo(padLeft + chartW, padTop + chartH);
        ctx.stroke();

        ctx.fillStyle = '#888';
        ctx.font = '10px Microsoft YaHei';
        ctx.fillText(maxVal.toFixed(0), 5, padTop + 10);
        ctx.fillText(minVal.toFixed(0), 5, padTop + chartH);
        ctx.fillText('现在', padLeft, padTop + chartH + 15);
        ctx.fillText(`+${data.forecast_minutes}min`, padLeft + chartW - 30, padTop + chartH + 15);
    }

    function renderQualityPrediction(data) {
        const container = document.getElementById('qualityPredResult');
        if (!container) return;

        if (data.status === 'insufficient_features' || data.status === 'error' || data.status === 'no_data') {
            container.innerHTML = `<div class="pred-message">${data.message || '缺少必要传感器数据'}</div>`;
            return;
        }

        const si = data.predictions?.si_content || {};
        const s = data.predictions?.s_content || {};

        const gradeColors = {
            '优': '#27ae60', '良': '#2ecc71', '合格': '#f1c40f',
            '偏高': '#e67e22', '超标': '#e74c3c'
        };

        let html = `
            <div class="quality-pred-grid">
                <div class="quality-pred-card">
                    <div class="quality-pred-header">🔬 硅含量预测</div>
                    <div class="quality-pred-value" style="color: ${gradeColors[si.grade] || '#fff'}">
                        ${si.value?.toFixed(4) || '--'}%
                    </div>
                    <div class="quality-pred-grade" style="background: ${gradeColors[si.grade] || '#555'}">
                        ${si.grade || '--'}
                    </div>
                    <div class="quality-pred-range">
                        置信区间: ${si.confidence_lower?.toFixed(4) || '--'}% ~ ${si.confidence_upper?.toFixed(4) || '--'}%
                    </div>
                    <div class="quality-pred-adjustment">💡 ${si.adjustment || '--'}</div>
                </div>
                <div class="quality-pred-card">
                    <div class="quality-pred-header">🧪 硫含量预测</div>
                    <div class="quality-pred-value" style="color: ${gradeColors[s.grade] || '#fff'}">
                        ${s.value?.toFixed(4) || '--'}%
                    </div>
                    <div class="quality-pred-grade" style="background: ${gradeColors[s.grade] || '#555'}">
                        ${s.grade || '--'}
                    </div>
                    <div class="quality-pred-range">
                        置信区间: ${s.confidence_lower?.toFixed(4) || '--'}% ~ ${s.confidence_upper?.toFixed(4) || '--'}%
                    </div>
                    <div class="quality-pred-adjustment">💡 ${s.adjustment || '--'}</div>
                </div>
            </div>
        `;

        if (data.feature_importances) {
            const features = Object.entries(data.feature_importances)
                .sort((a, b) => b[1] - a[1]).slice(0, 5);
            html += `
                <div class="feature-importance">
                    <div class="fi-title">特征重要性 (Top 5)</div>
                    ${features.map(([name, imp]) => `
                        <div class="fi-item">
                            <span class="fi-name">${name}</span>
                            <div class="fi-bar-bg"><div class="fi-bar" style="width: ${imp * 100}%"></div></div>
                            <span class="fi-val">${(imp * 100).toFixed(1)}%</span>
                        </div>
                    `).join('')}
                </div>
            `;
        }

        container.innerHTML = html;
    }

    function init() {
        setLocationDropdown();

        const locationSelect = document.getElementById('predLocationSelect');
        const forecastInput = document.getElementById('predForecastMin');
        const refreshBtn = document.getElementById('predRefreshBtn');

        if (locationSelect) {
            locationSelect.addEventListener('change', () => {
                if (currentFurnace) loadTemperaturePrediction(currentFurnace);
            });
        }
        if (refreshBtn) {
            refreshBtn.addEventListener('click', () => {
                if (currentFurnace) {
                    loadTemperaturePrediction(currentFurnace);
                    loadQualityPrediction(currentFurnace);
                }
            });
        }
    }

    function setFurnace(furnaceId) {
        currentFurnace = furnaceId;
        loadTemperaturePrediction(furnaceId);
        loadQualityPrediction(furnaceId);
    }

    return { init, setFurnace, loadTemperaturePrediction, loadQualityPrediction };
})();
