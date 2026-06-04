(function(global) {
    'use strict';

    const DEFAULT_OPTIONS = {
        API_BASE: 'http://localhost:8000/api',
        containerId: 'qualityPredictorContainer',
        onError: null,
        onSuccess: null
    };

    const GRADE_COLORS = {
        '优': '#27ae60',
        '良': '#2ecc71',
        '合格': '#f1c40f',
        '偏高': '#e67e22',
        '超标': '#e74c3c'
    };

    const GRADE_LEVELS = ['excellent', 'good', 'normal', 'high', 'exceed'];

    let options = {};
    let currentFurnaceId = null;
    let currentData = null;
    let container = null;
    let eventListeners = [];

    function init(customOptions) {
        options = Object.assign({}, DEFAULT_OPTIONS, customOptions);
        container = document.getElementById(options.containerId);

        if (!container) {
            const error = new Error(`[QualityPredictor] Container not found: ${options.containerId}`);
            console.error(error);
            if (options.onError) options.onError(error);
            return false;
        }

        renderBaseStructure();
        bindEvents();
        return true;
    }

    function setFurnace(furnaceId) {
        if (!furnaceId) {
            console.warn('[QualityPredictor] furnaceId is required');
            return false;
        }
        currentFurnaceId = furnaceId;
        return true;
    }

    async function loadPrediction() {
        if (!currentFurnaceId) {
            const error = new Error('[QualityPredictor] No furnace selected. Call setFurnace() first.');
            console.error(error);
            if (options.onError) options.onError(error);
            return null;
        }

        try {
            showLoading();
            const response = await fetch(
                `${options.API_BASE}/furnace/${currentFurnaceId}/quality-prediction`
            );

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const data = await response.json();
            currentData = data;

            if (data.status === 'error' || data.status === 'no_data' || data.status === 'insufficient_features') {
                showMessage(data.message || '数据不足，无法预测');
                return data;
            }

            render(data);

            if (options.onSuccess) {
                options.onSuccess(data);
            }

            return data;
        } catch (e) {
            console.error('[QualityPredictor] Load prediction error:', e);
            showMessage(`加载失败: ${e.message}`);
            if (options.onError) options.onError(e);
            return null;
        } finally {
            hideLoading();
        }
    }

    async function submitFeedback(actualSi, actualS) {
        if (!currentFurnaceId) {
            const error = new Error('[QualityPredictor] No furnace selected. Call setFurnace() first.');
            console.error(error);
            if (options.onError) options.onError(error);
            return null;
        }

        const si = parseFloat(actualSi);
        const s = parseFloat(actualS);

        if (isNaN(si) || si < 0 || si > 2) {
            const error = new Error('[QualityPredictor] Invalid Si value. Must be between 0 and 2.');
            console.error(error);
            if (options.onError) options.onError(error);
            return null;
        }

        if (isNaN(s) || s < 0 || s > 0.5) {
            const error = new Error('[QualityPredictor] Invalid S value. Must be between 0 and 0.5.');
            console.error(error);
            if (options.onError) options.onError(error);
            return null;
        }

        try {
            const payload = {
                furnace_id: currentFurnaceId,
                actual_si_content: si,
                actual_s_content: s,
                prediction_timestamp: currentData?.timestamp || new Date().toISOString()
            };

            const response = await fetch(
                `${options.API_BASE}/quality-prediction/feedback`,
                {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify(payload)
                }
            );

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const result = await response.json();
            showFeedbackSuccess();
            clearFeedbackForm();

            if (options.onSuccess) {
                options.onSuccess(result);
            }

            return result;
        } catch (e) {
            console.error('[QualityPredictor] Submit feedback error:', e);
            showFeedbackError(e.message);
            if (options.onError) options.onError(e);
            return null;
        }
    }

    function render(data) {
        if (!container) return;

        const si = data.predictions?.si_content || {};
        const s = data.predictions?.s_content || {};
        const rawMaterial = data.raw_material_info || {};
        const retrainStatus = data.retrain_status || {};
        const featureImportances = data.feature_importances || {};

        const html = `
            <div class="qp-header">
                <div class="qp-title">
                    <span class="qp-icon">🔩</span>
                    <span>铁水质量预测 - ${data.furnace_id || currentFurnaceId}</span>
                </div>
                <button class="qp-refresh-btn btn btn-primary btn-sm" id="qpRefreshBtn">
                    🔄 刷新
                </button>
            </div>

            <div class="qp-content">
                <div class="qp-prediction-section">
                    <div class="qp-section-title">预测结果</div>
                    <div class="qp-prediction-cards">
                        ${renderPredictionCard(si, '硅含量 (Si)', '🔬')}
                        ${renderPredictionCard(s, '硫含量 (S)', '🧪')}
                    </div>
                </div>

                <div class="qp-adjustment-section">
                    <div class="qp-section-title">调剂建议</div>
                    <div class="qp-adjustment-content">
                        ${renderAdjustmentItem(si, '硅含量')}
                        ${renderAdjustmentItem(s, '硫含量')}
                    </div>
                </div>

                <div class="qp-raw-material-section">
                    <div class="qp-section-title">原料特征信息</div>
                    <div class="qp-raw-material-grid">
                        ${renderRawMaterialInfo(rawMaterial)}
                    </div>
                </div>

                <div class="qp-retrain-section">
                    <div class="qp-section-title">模型重训练状态</div>
                    ${renderRetrainStatus(retrainStatus)}
                </div>

                <div class="qp-feature-importance-section">
                    <div class="qp-section-title">特征重要性</div>
                    <div class="qp-feature-chart-container">
                        <canvas id="qpFeatureChart" width="500" height="300"></canvas>
                    </div>
                </div>

                <div class="qp-feedback-section">
                    <div class="qp-section-title">实际质量反馈</div>
                    <div class="qp-feedback-form">
                        <div class="qp-feedback-row">
                            <label class="qp-feedback-label">
                                实际 Si 含量 (%):
                                <input type="number" id="qpActualSi" step="0.001" min="0" max="2" placeholder="例如: 0.45" class="qp-feedback-input">
                            </label>
                            <label class="qp-feedback-label">
                                实际 S 含量 (%):
                                <input type="number" id="qpActualS" step="0.001" min="0" max="0.5" placeholder="例如: 0.028" class="qp-feedback-input">
                            </label>
                        </div>
                        <div class="qp-feedback-actions">
                            <button class="btn btn-success" id="qpSubmitFeedbackBtn">提交反馈</button>
                            <span class="qp-feedback-message" id="qpFeedbackMessage"></span>
                        </div>
                    </div>
                </div>
            </div>
        `;

        const contentContainer = container.querySelector('.qp-content-container');
        if (contentContainer) {
            contentContainer.innerHTML = html;
        }

        if (Object.keys(featureImportances).length > 0) {
            drawFeatureImportanceChart(featureImportances);
        }

        bindDynamicEvents();
    }

    function renderPredictionCard(pred, title, icon) {
        const grade = pred.grade || '--';
        const color = GRADE_COLORS[grade] || '#555';
        const value = pred.value !== undefined ? pred.value.toFixed(4) : '--';
        const unit = pred.unit || '%';
        const std = pred.confidence_std !== undefined ? pred.confidence_std.toFixed(4) : '--';
        const lower = pred.value !== undefined && pred.confidence_std !== undefined
            ? (pred.value - pred.confidence_std).toFixed(4) : '--';
        const upper = pred.value !== undefined && pred.confidence_std !== undefined
            ? (pred.value + pred.confidence_std).toFixed(4) : '--';

        return `
            <div class="qp-prediction-card">
                <div class="qp-card-header">
                    <span class="qp-card-icon">${icon}</span>
                    <span class="qp-card-title">${title}</span>
                </div>
                <div class="qp-card-value" style="color: ${color}">
                    ${value}${unit}
                </div>
                <div class="qp-card-grade" style="background: ${color}">
                    ${grade}
                </div>
                <div class="qp-card-confidence">
                    <div class="qp-confidence-label">置信区间</div>
                    <div class="qp-confidence-range">${lower} ~ ${upper} ${unit}</div>
                    <div class="qp-confidence-std">±${std} ${unit}</div>
                </div>
            </div>
        `;
    }

    function renderAdjustmentItem(pred, name) {
        const adjustment = pred.adjustment || '暂无建议';
        const level = pred.level || 'normal';
        const levelIcons = {
            'excellent': '✅',
            'good': '👍',
            'normal': '👀',
            'high': '⚠️',
            'exceed': '🚨'
        };
        const icon = levelIcons[level] || 'ℹ️';

        return `
            <div class="qp-adjustment-item qp-adjustment-${level}">
                <span class="qp-adjustment-icon">${icon}</span>
                <span class="qp-adjustment-name">${name}:</span>
                <span class="qp-adjustment-text">${adjustment}</span>
            </div>
        `;
    }

    function renderRawMaterialInfo(rawMaterial) {
        if (!rawMaterial || Object.keys(rawMaterial).length === 0) {
            return '<div class="qp-no-data">暂无原料信息</div>';
        }

        return Object.entries(rawMaterial)
            .slice(0, 8)
            .map(([key, value]) => {
                const displayValue = typeof value === 'number'
                    ? (value % 1 === 0 ? value : value.toFixed(2))
                    : String(value);
                return `
                    <div class="qp-raw-material-item">
                        <div class="qp-raw-material-label">${formatLabel(key)}</div>
                        <div class="qp-raw-material-value">${displayValue}</div>
                    </div>
                `;
            })
            .join('');
    }

    function renderRetrainStatus(retrainStatus) {
        if (!retrainStatus || Object.keys(retrainStatus).length === 0) {
            return '<div class="qp-no-data">暂无重训练状态</div>';
        }

        const status = retrainStatus.status || 'unknown';
        const statusColors = {
            'idle': '#3498db',
            'training': '#f1c40f',
            'completed': '#27ae60',
            'failed': '#e74c3c'
        };
        const statusLabels = {
            'idle': '空闲',
            'training': '训练中',
            'completed': '已完成',
            'failed': '失败'
        };
        const color = statusColors[status] || '#888';
        const label = statusLabels[status] || status;

        let progressHtml = '';
        if (retrainStatus.progress !== undefined) {
            progressHtml = `
                <div class="qp-retrain-progress">
                    <div class="qp-retrain-progress-bar-bg">
                        <div class="qp-retrain-progress-bar" style="width: ${retrainStatus.progress}%; background: ${color}"></div>
                    </div>
                    <span class="qp-retrain-progress-text">${retrainStatus.progress}%</span>
                </div>
            `;
        }

        return `
            <div class="qp-retrain-content">
                <div class="qp-retrain-status-row">
                    <span class="qp-retrain-status-badge" style="background: ${color}">${label}</span>
                    ${retrainStatus.last_trained ? `<span class="qp-retrain-time">上次训练: ${retrainStatus.last_trained}</span>` : ''}
                </div>
                ${progressHtml}
                ${retrainStatus.accuracy ? `<div class="qp-retrain-metric">模型准确率: ${(retrainStatus.accuracy * 100).toFixed(1)}%</div>` : ''}
                ${retrainStatus.message ? `<div class="qp-retrain-message">${retrainStatus.message}</div>` : ''}
            </div>
        `;
    }

    function drawFeatureImportanceChart(featureImportances) {
        const canvas = document.getElementById('qpFeatureChart');
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        const dpr = window.devicePixelRatio || 1;

        canvas.width = canvas.offsetWidth * dpr;
        canvas.height = canvas.offsetHeight * dpr;
        ctx.scale(dpr, dpr);

        const width = canvas.offsetWidth;
        const height = canvas.offsetHeight;

        ctx.clearRect(0, 0, width, height);

        const features = Object.entries(featureImportances)
            .sort((a, b) => b[1] - a[1])
            .slice(0, 10);

        if (features.length === 0) {
            ctx.fillStyle = '#888';
            ctx.font = '12px Microsoft YaHei';
            ctx.textAlign = 'center';
            ctx.fillText('暂无特征重要性数据', width / 2, height / 2);
            return;
        }

        const padLeft = 120;
        const padRight = 50;
        const padTop = 20;
        const padBottom = 20;
        const chartWidth = width - padLeft - padRight;
        const chartHeight = height - padTop - padBottom;

        const barHeight = Math.min(25, (chartHeight - (features.length - 1) * 8) / features.length);
        const barGap = 8;

        const maxValue = Math.max(...features.map(f => f[1]), 0.01);

        const gradient = ctx.createLinearGradient(padLeft, 0, padLeft + chartWidth, 0);
        gradient.addColorStop(0, '#3498db');
        gradient.addColorStop(1, '#2ecc71');

        features.forEach(([name, value], index) => {
            const y = padTop + index * (barHeight + barGap);
            const barWidth = (value / maxValue) * chartWidth;

            ctx.fillStyle = gradient;
            ctx.beginPath();
            ctx.roundRect(padLeft, y, barWidth, barHeight, 4);
            ctx.fill();

            ctx.fillStyle = '#ccc';
            ctx.font = '11px Microsoft YaHei';
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            ctx.fillText(formatLabel(name), padLeft - 10, y + barHeight / 2);

            ctx.fillStyle = '#888';
            ctx.textAlign = 'left';
            ctx.fillText(`${(value * 100).toFixed(1)}%`, padLeft + barWidth + 8, y + barHeight / 2);
        });

        ctx.strokeStyle = 'rgba(255, 255, 255, 0.1)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft, padTop);
        ctx.lineTo(padLeft, padTop + chartHeight);
        ctx.stroke();
    }

    function renderBaseStructure() {
        container.innerHTML = `
            <div class="quality-predictor">
                <div class="qp-loading" id="qpLoading" style="display: none;">
                    <div class="qp-loading-spinner"></div>
                    <span>加载中...</span>
                </div>
                <div class="qp-message" id="qpMessage" style="display: none;"></div>
                <div class="qp-content-container"></div>
            </div>
        `;
        injectStyles();
    }

    function injectStyles() {
        if (document.getElementById('qp-styles')) return;

        const style = document.createElement('style');
        style.id = 'qp-styles';
        style.textContent = `
            .quality-predictor {
                font-family: 'Microsoft YaHei', Arial, sans-serif;
                background: rgba(0, 0, 0, 0.2);
                border-radius: 10px;
                padding: 20px;
                color: #fff;
                min-width: 300px;
            }

            .qp-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 20px;
                padding-bottom: 15px;
                border-bottom: 2px solid rgba(255, 255, 255, 0.1);
            }

            .qp-title {
                font-size: 18px;
                font-weight: bold;
                display: flex;
                align-items: center;
                gap: 8px;
            }

            .qp-icon {
                font-size: 22px;
            }

            .qp-refresh-btn {
                font-size: 12px;
            }

            .qp-content {
                display: flex;
                flex-direction: column;
                gap: 20px;
            }

            .qp-section-title {
                font-size: 14px;
                color: #aaa;
                margin-bottom: 12px;
                font-weight: bold;
            }

            .qp-prediction-cards {
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 15px;
            }

            .qp-prediction-card {
                background: rgba(255, 255, 255, 0.05);
                border-radius: 10px;
                padding: 15px;
                text-align: center;
                border: 1px solid rgba(255, 255, 255, 0.1);
            }

            .qp-card-header {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 6px;
                margin-bottom: 10px;
            }

            .qp-card-icon {
                font-size: 16px;
            }

            .qp-card-title {
                font-size: 13px;
                color: #aaa;
            }

            .qp-card-value {
                font-size: 28px;
                font-weight: bold;
                margin-bottom: 8px;
            }

            .qp-card-grade {
                display: inline-block;
                padding: 4px 14px;
                border-radius: 12px;
                font-size: 13px;
                font-weight: bold;
                margin-bottom: 10px;
            }

            .qp-card-confidence {
                background: rgba(0, 0, 0, 0.2);
                border-radius: 6px;
                padding: 8px;
                font-size: 11px;
            }

            .qp-confidence-label {
                color: #888;
                margin-bottom: 4px;
            }

            .qp-confidence-range {
                color: #ccc;
                margin-bottom: 2px;
            }

            .qp-confidence-std {
                color: #666;
            }

            .qp-adjustment-content {
                display: flex;
                flex-direction: column;
                gap: 10px;
            }

            .qp-adjustment-item {
                display: flex;
                align-items: center;
                gap: 8px;
                padding: 12px 15px;
                border-radius: 8px;
                background: rgba(255, 255, 255, 0.05);
                border-left: 3px solid #3498db;
            }

            .qp-adjustment-excellent { border-left-color: #27ae60; background: rgba(39, 174, 96, 0.1); }
            .qp-adjustment-good { border-left-color: #2ecc71; background: rgba(46, 204, 113, 0.1); }
            .qp-adjustment-normal { border-left-color: #f1c40f; background: rgba(241, 196, 15, 0.1); }
            .qp-adjustment-high { border-left-color: #e67e22; background: rgba(230, 126, 34, 0.1); }
            .qp-adjustment-exceed { border-left-color: #e74c3c; background: rgba(231, 76, 60, 0.1); }

            .qp-adjustment-icon {
                font-size: 18px;
            }

            .qp-adjustment-name {
                font-weight: bold;
                color: #ccc;
                min-width: 60px;
            }

            .qp-adjustment-text {
                color: #fff;
                flex: 1;
            }

            .qp-raw-material-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
                gap: 10px;
            }

            .qp-raw-material-item {
                background: rgba(255, 255, 255, 0.05);
                border-radius: 6px;
                padding: 10px;
                text-align: center;
            }

            .qp-raw-material-label {
                font-size: 11px;
                color: #888;
                margin-bottom: 4px;
            }

            .qp-raw-material-value {
                font-size: 15px;
                font-weight: bold;
                color: #3498db;
            }

            .qp-retrain-content {
                background: rgba(255, 255, 255, 0.05);
                border-radius: 8px;
                padding: 15px;
            }

            .qp-retrain-status-row {
                display: flex;
                align-items: center;
                gap: 15px;
                margin-bottom: 10px;
                flex-wrap: wrap;
            }

            .qp-retrain-status-badge {
                padding: 4px 12px;
                border-radius: 12px;
                font-size: 12px;
                font-weight: bold;
            }

            .qp-retrain-time {
                font-size: 12px;
                color: #888;
            }

            .qp-retrain-progress {
                display: flex;
                align-items: center;
                gap: 10px;
                margin: 10px 0;
            }

            .qp-retrain-progress-bar-bg {
                flex: 1;
                height: 8px;
                background: rgba(255, 255, 255, 0.1);
                border-radius: 4px;
                overflow: hidden;
            }

            .qp-retrain-progress-bar {
                height: 100%;
                border-radius: 4px;
                transition: width 0.3s;
            }

            .qp-retrain-progress-text {
                font-size: 12px;
                color: #888;
                min-width: 40px;
            }

            .qp-retrain-metric {
                font-size: 13px;
                color: #2ecc71;
                margin-top: 8px;
            }

            .qp-retrain-message {
                font-size: 12px;
                color: #888;
                margin-top: 8px;
            }

            .qp-feature-chart-container {
                background: rgba(0, 0, 0, 0.2);
                border-radius: 8px;
                padding: 10px;
            }

            #qpFeatureChart {
                width: 100%;
                height: 300px;
            }

            .qp-feedback-form {
                background: rgba(255, 255, 255, 0.05);
                border-radius: 8px;
                padding: 15px;
            }

            .qp-feedback-row {
                display: flex;
                gap: 20px;
                margin-bottom: 15px;
                flex-wrap: wrap;
            }

            .qp-feedback-label {
                display: flex;
                flex-direction: column;
                gap: 5px;
                font-size: 13px;
                color: #aaa;
                flex: 1;
                min-width: 180px;
            }

            .qp-feedback-input {
                background: rgba(255, 255, 255, 0.1);
                border: 1px solid rgba(255, 255, 255, 0.2);
                border-radius: 5px;
                padding: 8px 12px;
                color: #fff;
                font-size: 14px;
                font-family: 'Microsoft YaHei', Arial, sans-serif;
            }

            .qp-feedback-input:focus {
                outline: none;
                border-color: #3498db;
            }

            .qp-feedback-input::placeholder {
                color: #666;
            }

            .qp-feedback-actions {
                display: flex;
                align-items: center;
                gap: 15px;
            }

            .qp-feedback-message {
                font-size: 13px;
            }

            .qp-feedback-success {
                color: #27ae60;
            }

            .qp-feedback-error {
                color: #e74c3c;
            }

            .qp-loading {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 10px;
                padding: 40px;
                color: #888;
            }

            .qp-loading-spinner {
                width: 24px;
                height: 24px;
                border: 3px solid rgba(255, 255, 255, 0.1);
                border-top-color: #3498db;
                border-radius: 50%;
                animation: qp-spin 0.8s linear infinite;
            }

            @keyframes qp-spin {
                to { transform: rotate(360deg); }
            }

            .qp-message {
                text-align: center;
                padding: 30px;
                color: #888;
                background: rgba(255, 255, 255, 0.05);
                border-radius: 8px;
            }

            .qp-message-error {
                color: #e74c3c;
                background: rgba(231, 76, 60, 0.1);
            }

            .qp-no-data {
                text-align: center;
                padding: 20px;
                color: #666;
                background: rgba(255, 255, 255, 0.03);
                border-radius: 6px;
            }

            .btn {
                padding: 8px 16px;
                border: none;
                border-radius: 5px;
                cursor: pointer;
                font-size: 13px;
                font-family: 'Microsoft YaHei', Arial, sans-serif;
                transition: all 0.3s;
            }

            .btn-primary {
                background: #3498db;
                color: #fff;
            }

            .btn-primary:hover {
                background: #2980b9;
            }

            .btn-success {
                background: #27ae60;
                color: #fff;
            }

            .btn-success:hover {
                background: #219a52;
            }

            .btn-sm {
                padding: 6px 12px;
                font-size: 12px;
            }

            input::-webkit-outer-spin-button,
            input::-webkit-inner-spin-button {
                -webkit-appearance: none;
                margin: 0;
            }

            input[type=number] {
                -moz-appearance: textfield;
            }
        `;
        document.head.appendChild(style);
    }

    function bindEvents() {
        const refreshBtn = container.querySelector('#qpRefreshBtn');
        if (refreshBtn) {
            const handler = () => loadPrediction();
            refreshBtn.addEventListener('click', handler);
            eventListeners.push({ element: refreshBtn, event: 'click', handler });
        }
    }

    function bindDynamicEvents() {
        const refreshBtn = container.querySelector('#qpRefreshBtn');
        if (refreshBtn) {
            const existing = eventListeners.find(el => el.element === refreshBtn);
            if (!existing) {
                const handler = () => loadPrediction();
                refreshBtn.addEventListener('click', handler);
                eventListeners.push({ element: refreshBtn, event: 'click', handler });
            }
        }

        const submitBtn = container.querySelector('#qpSubmitFeedbackBtn');
        if (submitBtn) {
            const existing = eventListeners.find(el => el.element === submitBtn);
            if (existing) {
                submitBtn.removeEventListener('click', existing.handler);
                eventListeners = eventListeners.filter(el => el.element !== submitBtn);
            }
            const handler = () => {
                const siInput = container.querySelector('#qpActualSi');
                const sInput = container.querySelector('#qpActualS');
                submitFeedback(siInput?.value, sInput?.value);
            };
            submitBtn.addEventListener('click', handler);
            eventListeners.push({ element: submitBtn, event: 'click', handler });
        }
    }

    function showLoading() {
        const loading = container.querySelector('#qpLoading');
        const message = container.querySelector('#qpMessage');
        const content = container.querySelector('.qp-content-container');
        if (loading) loading.style.display = 'flex';
        if (message) message.style.display = 'none';
        if (content) content.style.display = 'none';
    }

    function hideLoading() {
        const loading = container.querySelector('#qpLoading');
        const content = container.querySelector('.qp-content-container');
        if (loading) loading.style.display = 'none';
        if (content) content.style.display = 'block';
    }

    function showMessage(msg, isError = false) {
        const loading = container.querySelector('#qpLoading');
        const message = container.querySelector('#qpMessage');
        const content = container.querySelector('.qp-content-container');
        if (loading) loading.style.display = 'none';
        if (content) content.style.display = 'none';
        if (message) {
            message.textContent = msg;
            message.style.display = 'block';
            message.className = isError ? 'qp-message qp-message-error' : 'qp-message';
        }
    }

    function showFeedbackSuccess() {
        const msgEl = container.querySelector('#qpFeedbackMessage');
        if (msgEl) {
            msgEl.textContent = '✅ 反馈提交成功，感谢您的数据支持！';
            msgEl.className = 'qp-feedback-message qp-feedback-success';
            setTimeout(() => {
                if (msgEl) msgEl.textContent = '';
            }, 3000);
        }
    }

    function showFeedbackError(msg) {
        const msgEl = container.querySelector('#qpFeedbackMessage');
        if (msgEl) {
            msgEl.textContent = `❌ 提交失败: ${msg}`;
            msgEl.className = 'qp-feedback-message qp-feedback-error';
        }
    }

    function clearFeedbackForm() {
        const siInput = container.querySelector('#qpActualSi');
        const sInput = container.querySelector('#qpActualS');
        if (siInput) siInput.value = '';
        if (sInput) sInput.value = '';
    }

    function formatLabel(key) {
        const labelMap = {
            'sinter_ratio': '烧结矿比例',
            'pellet_ratio': '球团矿比例',
            'lump_ratio': '块矿比例',
            'coke_ratio': '焦炭比例',
            'coal_rate': '煤比',
            'ore_coke_ratio': '矿焦比',
            'blast_velocity': '风速',
            'blast_temp': '风温',
            'blast_pressure': '风压',
            'top_pressure': '顶压',
            'si_content': '硅含量',
            's_content': '硫含量',
            'temperature': '温度',
            'fe_content': '铁含量',
            'feo_content': 'FeO含量'
        };
        return labelMap[key] || key;
    }

    function destroy() {
        eventListeners.forEach(({ element, event, handler }) => {
            if (element && element.removeEventListener) {
                element.removeEventListener(event, handler);
            }
        });
        eventListeners = [];

        const style = document.getElementById('qp-styles');
        if (style) {
            style.remove();
        }

        if (container) {
            container.innerHTML = '';
        }

        currentFurnaceId = null;
        currentData = null;
        options = {};
        container = null;
    }

    const QualityPredictor = {
        init: init,
        setFurnace: setFurnace,
        loadPrediction: loadPrediction,
        submitFeedback: submitFeedback,
        render: render,
        destroy: destroy,
        GRADE_COLORS: GRADE_COLORS,
        GRADE_LEVELS: GRADE_LEVELS
    };

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = QualityPredictor;
    } else {
        global.QualityPredictor = QualityPredictor;
    }

})(typeof window !== 'undefined' ? window : this);
