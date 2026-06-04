(function(global) {
    'use strict';

    const LOCATIONS = [
        { value: 'shaft', label: '炉身' },
        { value: 'hearth', label: '炉缸' },
        { value: 'tuyere', label: '风口' },
        { value: 'taphole', label: '出铁口' }
    ];

    const FORECAST_OPTIONS = [
        { value: 30, label: '30分钟' },
        { value: 60, label: '60分钟' },
        { value: 120, label: '2小时' }
    ];

    const DEFAULT_OPTIONS = {
        API_BASE: 'http://localhost:8000/api',
        containerId: 'tempForecasterContainer',
        defaultLocation: 'shaft',
        defaultForecastMinutes: 60,
        onError: null,
        onSuccess: null
    };

    let options = {};
    let state = {
        container: null,
        canvas: null,
        ctx: null,
        currentFurnace: null,
        currentLocation: 'shaft',
        currentForecastMinutes: 60,
        currentData: null,
        isLoading: false,
        resizeObserver: null,
        eventListeners: []
    };

    function init(customOptions) {
        options = Object.assign({}, DEFAULT_OPTIONS, customOptions || {});
        state.currentLocation = options.defaultLocation;
        state.currentForecastMinutes = options.defaultForecastMinutes;

        state.container = document.getElementById(options.containerId);
        if (!state.container) {
            const error = new Error(`[TempForecaster] Container not found: ${options.containerId}`);
            console.error(error);
            if (options.onError) options.onError(error);
            return false;
        }

        renderContainer();
        bindEvents();
        setupResizeObserver();
        return true;
    }

    function setFurnace(furnaceId) {
        if (!furnaceId) {
            console.warn('[TempForecaster] furnaceId is required');
            return false;
        }
        state.currentFurnace = furnaceId;
        loadPrediction(state.currentLocation, state.currentForecastMinutes);
        return true;
    }

    async function loadPrediction(location, forecastMinutes) {
        if (!state.currentFurnace) {
            const error = new Error('[TempForecaster] No furnace selected. Call setFurnace() first.');
            console.error(error);
            if (options.onError) options.onError(error);
            render({ status: 'no_furnace', message: '请先选择高炉' });
            return null;
        }

        state.currentLocation = location || state.currentLocation;
        state.currentForecastMinutes = forecastMinutes || state.currentForecastMinutes;

        updateControlsState();
        showLoading();

        try {
            const resp = await fetch(
                `${options.API_BASE}/furnace/${state.currentFurnace}/temperature-prediction?location=${state.currentLocation}&forecast_minutes=${state.currentForecastMinutes}`
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();
            state.currentData = data;

            if (data.status === 'error' || data.status === 'insufficient_data') {
                render({ status: data.status, message: data.message || '数据不足，无法预测' });
                return data;
            }

            render(data);

            if (options.onSuccess) {
                options.onSuccess(data);
            }

            return data;
        } catch (e) {
            console.error('[TempForecaster] Load prediction error:', e);
            render({
                status: 'error',
                message: `加载失败: ${e.message || '网络错误'}`
            });
            if (options.onError) options.onError(e);
            return null;
        } finally {
            hideLoading();
        }
    }

    function render(data) {
        if (!state.container) return;

        const resultArea = state.container.querySelector('.tf-result-area');
        if (!resultArea) return;

        if (data.status === 'no_furnace' || data.status === 'error' || data.status === 'insufficient_data') {
            resultArea.innerHTML = `<div class="tf-message">${data.message || '数据不足，无法预测'}</div>`;
            return;
        }

        if (data.status !== 'success') {
            resultArea.innerHTML = `<div class="tf-message">${data.message || '未知状态'}</div>`;
            return;
        }

        resultArea.innerHTML = buildResultHTML(data);
        drawChart(data);
    }

    function destroy() {
        if (state.resizeObserver) {
            state.resizeObserver.disconnect();
            state.resizeObserver = null;
        }

        state.eventListeners.forEach(function(listener) {
            listener.element.removeEventListener(listener.event, listener.handler);
        });
        state.eventListeners = [];

        if (state.container) {
            state.container.innerHTML = '';
        }

        state.container = null;
        state.canvas = null;
        state.ctx = null;
        state.currentFurnace = null;
        state.currentData = null;
        state.isLoading = false;
        options = {};
    }

    function renderContainer() {
        state.container.innerHTML = `
            <div class="tf-container">
                <div class="tf-controls">
                    <label class="tf-label">
                        <span>位置:</span>
                        <select class="tf-location-select">
                            ${LOCATIONS.map(function(o) { return `<option value="${o.value}">${o.label}</option>`; }).join('')}
                        </select>
                    </label>
                    <label class="tf-label">
                        <span>预测时长:</span>
                        <select class="tf-forecast-select">
                            ${FORECAST_OPTIONS.map(function(o) { return `<option value="${o.value}">${o.label}</option>`; }).join('')}
                        </select>
                    </label>
                    <button class="tf-refresh-btn btn btn-primary btn-sm" type="button">
                        🔄 刷新
                    </button>
                </div>
                <div class="tf-result-area"></div>
            </div>
        `;

        const locationSelect = state.container.querySelector('.tf-location-select');
        const forecastSelect = state.container.querySelector('.tf-forecast-select');
        if (locationSelect) locationSelect.value = state.currentLocation;
        if (forecastSelect) forecastSelect.value = state.currentForecastMinutes;
    }

    function bindEvents() {
        const locationSelect = state.container.querySelector('.tf-location-select');
        const forecastSelect = state.container.querySelector('.tf-forecast-select');
        const refreshBtn = state.container.querySelector('.tf-refresh-btn');

        if (locationSelect) {
            const handler = function(e) {
                state.currentLocation = e.target.value;
                if (state.currentFurnace) {
                    loadPrediction(state.currentLocation, state.currentForecastMinutes);
                }
            };
            locationSelect.addEventListener('change', handler);
            state.eventListeners.push({ element: locationSelect, event: 'change', handler: handler });
        }
        if (forecastSelect) {
            const handler = function(e) {
                state.currentForecastMinutes = parseInt(e.target.value);
                if (state.currentFurnace) {
                    loadPrediction(state.currentLocation, state.currentForecastMinutes);
                }
            };
            forecastSelect.addEventListener('change', handler);
            state.eventListeners.push({ element: forecastSelect, event: 'change', handler: handler });
        }
        if (refreshBtn) {
            const handler = function() {
                if (state.currentFurnace) {
                    loadPrediction(state.currentLocation, state.currentForecastMinutes);
                }
            };
            refreshBtn.addEventListener('click', handler);
            state.eventListeners.push({ element: refreshBtn, event: 'click', handler: handler });
        }
    }

    function setupResizeObserver() {
        if (typeof ResizeObserver !== 'undefined') {
            state.resizeObserver = new ResizeObserver(function() {
                if (state.currentData && state.currentData.status === 'success') {
                    drawChart(state.currentData);
                }
            });
            state.resizeObserver.observe(state.container);
        }
    }

    function updateControlsState() {
        const locationSelect = state.container.querySelector('.tf-location-select');
        const forecastSelect = state.container.querySelector('.tf-forecast-select');
        const refreshBtn = state.container.querySelector('.tf-refresh-btn');

        const disabled = state.isLoading || !state.currentFurnace;
        if (locationSelect) locationSelect.disabled = disabled;
        if (forecastSelect) forecastSelect.disabled = disabled;
        if (refreshBtn) refreshBtn.disabled = disabled;
    }

    function showLoading() {
        state.isLoading = true;
        updateControlsState();
        const resultArea = state.container.querySelector('.tf-result-area');
        if (resultArea) {
            resultArea.innerHTML = `
                <div class="tf-loading">
                    <div class="tf-spinner"></div>
                    <span>加载中...</span>
                </div>
            `;
        }
    }

    function hideLoading() {
        state.isLoading = false;
        updateControlsState();
    }

    function buildResultHTML(data) {
        const trendIcon = data.trend_direction === '上升' ? '📈' :
                          data.trend_direction === '下降' ? '📉' : '➡️';

        let html = `
            <div class="tf-summary">
                <div class="tf-stat">
                    <span class="tf-stat-label">当前温度</span>
                    <span class="tf-stat-value">${data.current_level != null ? data.current_level.toFixed(1) : '--'}℃</span>
                </div>
                <div class="tf-stat">
                    <span class="tf-stat-label">趋势方向</span>
                    <span class="tf-stat-value">${trendIcon} ${data.trend_direction || '--'}</span>
                </div>
                <div class="tf-stat">
                    <span class="tf-stat-label">波动率</span>
                    <span class="tf-stat-value">${data.volatility_cv != null ? (data.volatility_cv * 100).toFixed(2) : '--'}%</span>
                </div>
                <div class="tf-stat">
                    <span class="tf-stat-label">使用模型</span>
                    <span class="tf-stat-value">${data.model_cn || data.model_used || '--'}</span>
                </div>
            </div>
            <div class="tf-chart-wrapper">
                <canvas class="tf-chart-canvas"></canvas>
            </div>
        `;

        if (data.alerts && data.alerts.length > 0) {
            html += `<div class="tf-alerts-title">⚠️ 预警提示</div>`;
            html += data.alerts.map(function(a) {
                return `
                <div class="tf-alert tf-alert-${a.severity || 'warning'}">
                    ${a.message || '预警信息'}
                </div>
            `;
            }).join('');
        }

        return html;
    }

    function drawChart(data) {
        state.canvas = state.container.querySelector('.tf-chart-canvas');
        if (!state.canvas || !data.predictions || data.predictions.length === 0) return;

        state.ctx = state.canvas.getContext('2d');

        const wrapper = state.canvas.parentElement;
        const dpr = window.devicePixelRatio || 1;
        const rect = wrapper.getBoundingClientRect();

        state.canvas.width = rect.width * dpr;
        state.canvas.height = 200 * dpr;
        state.canvas.style.width = rect.width + 'px';
        state.canvas.style.height = '200px';
        state.ctx.scale(dpr, dpr);

        const width = rect.width;
        const height = 200;

        state.ctx.clearRect(0, 0, width, height);

        const predictions = data.predictions;
        const values = predictions.map(function(p) { return p.predicted_value; });
        const uppers = predictions.map(function(p) { return p.confidence_upper; });
        const lowers = predictions.map(function(p) { return p.confidence_lower; });

        const allVals = values.concat(uppers, lowers);
        const minVal = Math.min.apply(null, allVals) * 0.99;
        const maxVal = Math.max.apply(null, allVals) * 1.01;
        const range = maxVal - minVal || 1;

        const padLeft = 55;
        const padRight = 15;
        const padTop = 15;
        const padBottom = 35;
        const chartW = width - padLeft - padRight;
        const chartH = height - padTop - padBottom;

        state.ctx.fillStyle = 'rgba(39, 174, 96, 0.1)';
        const normalMin = 1500;
        const normalMax = 1600;
        if (normalMin >= minVal && normalMax <= maxVal) {
            const y1 = padTop + chartH - ((normalMax - minVal) / range) * chartH;
            const y2 = padTop + chartH - ((normalMin - minVal) / range) * chartH;
            state.ctx.fillRect(padLeft, Math.min(y1, y2), chartW, Math.abs(y2 - y1));
        }

        state.ctx.fillStyle = 'rgba(0, 150, 255, 0.15)';
        state.ctx.beginPath();
        for (let i = 0; i < predictions.length; i++) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const yU = padTop + chartH - ((uppers[i] - minVal) / range) * chartH;
            if (i === 0) { state.ctx.moveTo(x, yU); }
            else { state.ctx.lineTo(x, yU); }
        }
        for (let i = predictions.length - 1; i >= 0; i--) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const yL = padTop + chartH - ((lowers[i] - minVal) / range) * chartH;
            state.ctx.lineTo(x, yL);
        }
        state.ctx.closePath();
        state.ctx.fill();

        state.ctx.setLineDash([6, 4]);
        state.ctx.strokeStyle = '#e74c3c';
        state.ctx.lineWidth = 2;
        state.ctx.beginPath();
        predictions.forEach(function(p, i) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const y = padTop + chartH - ((p.predicted_value - minVal) / range) * chartH;
            if (i === 0) state.ctx.moveTo(x, y);
            else state.ctx.lineTo(x, y);
        });
        state.ctx.stroke();
        state.ctx.setLineDash([]);

        predictions.forEach(function(p, i) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const y = padTop + chartH - ((p.predicted_value - minVal) / range) * chartH;
            const deviation = p.deviation_pct || 0;
            state.ctx.beginPath();
            state.ctx.arc(x, y, 4, 0, Math.PI * 2);
            state.ctx.fillStyle = deviation > 20 ? '#e74c3c' : deviation > 10 ? '#f1c40f' : '#3498db';
            state.ctx.fill();
        });

        state.ctx.strokeStyle = '#666';
        state.ctx.lineWidth = 1;
        state.ctx.beginPath();
        state.ctx.moveTo(padLeft, padTop);
        state.ctx.lineTo(padLeft, padTop + chartH);
        state.ctx.lineTo(padLeft + chartW, padTop + chartH);
        state.ctx.stroke();

        state.ctx.fillStyle = '#999';
        state.ctx.font = '11px Microsoft YaHei';
        state.ctx.fillText(maxVal.toFixed(0), 5, padTop + 4);
        state.ctx.fillText(minVal.toFixed(0), 5, padTop + chartH + 4);

        const forecastMinutes = data.forecast_minutes || state.currentForecastMinutes;
        const xStep = Math.max(1, Math.floor(predictions.length / 4));
        for (let i = 0; i < predictions.length; i += xStep) {
            const x = padLeft + (i / (predictions.length - 1 || 1)) * chartW;
            const mins = predictions[i].minutes_ahead || i * (forecastMinutes / (predictions.length - 1 || 1));
            state.ctx.fillText('+' + mins.toFixed(0) + 'min', x - 20, padTop + chartH + 18);
        }

        state.ctx.fillStyle = '#888';
        state.ctx.font = '10px Microsoft YaHei';
        state.ctx.fillText('预测时间', width / 2 - 25, height - 5);

        state.ctx.save();
        state.ctx.translate(12, height / 2 + 20);
        state.ctx.rotate(-Math.PI / 2);
        state.ctx.fillText('温度 (℃)', -20, 0);
        state.ctx.restore();
    }

    const TempForecaster = {
        init: init,
        setFurnace: setFurnace,
        loadPrediction: loadPrediction,
        render: render,
        destroy: destroy
    };

    global.TempForecaster = TempForecaster;

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = TempForecaster;
    }

})(typeof window !== 'undefined' ? window : this);
