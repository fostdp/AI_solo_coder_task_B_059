(function() {
    'use strict';

    const DEFAULT_API_BASE = 'http://localhost:8000/api';
    const FURNACES = ['BF1', 'BF2', 'BF3', 'BF4'];
    const FURNACE_COLORS = {
        'BF1': '#3498db',
        'BF2': '#e74c3c',
        'BF3': '#27ae60',
        'BF4': '#f39c12'
    };

    const METRIC_OPTIONS = [
        { value: 'utilization_coefficient', label: '利用系数' },
        { value: 'coke_ratio', label: '焦比' },
        { value: 'fuel_ratio', label: '燃料比' },
        { value: 'gas_utilization', label: '煤气利用率' },
        { value: 'avg_taphole_temp', label: '平均铁水温度' }
    ];

    const METRIC_NAMES = {
        'utilization_coefficient': '利用系数 (t/m³·d)',
        'coke_ratio': '焦比 (kg/t)',
        'fuel_ratio': '燃料比 (kg/t)',
        'gas_utilization': '煤气利用率 (%)',
        'avg_taphole_temp': '平均铁水温度 (℃)'
    };

    const PERIOD_OPTIONS = [
        { value: 6, label: '6小时' },
        { value: 12, label: '12小时' },
        { value: 24, label: '24小时' },
        { value: 168, label: '7天' },
        { value: 720, label: '30天' }
    ];

    let state = {
        container: null,
        apiBase: DEFAULT_API_BASE,
        currentMetric: 'utilization_coefficient',
        currentPeriod: 24,
        normalizeByCycle: false,
        kpiCanvas: null,
        trendCanvas: null,
        kpiCtx: null,
        trendCtx: null,
        currentKpiData: null,
        currentTrendData: null,
        boundRefreshHandler: null,
        boundMetricChangeHandler: null,
        boundPeriodChangeHandler: null,
        boundNormalizeChangeHandler: null
    };

    function init(options) {
        if (!options || !options.container) {
            throw new Error('[MultiFurnaceCompare] 初始化失败：必须提供 container 元素');
        }

        state.container = typeof options.container === 'string'
            ? document.querySelector(options.container)
            : options.container;

        if (!state.container) {
            throw new Error('[MultiFurnaceCompare] 初始化失败：找不到指定的容器元素');
        }

        state.apiBase = options.apiBase || DEFAULT_API_BASE;
        state.currentMetric = options.defaultMetric || 'utilization_coefficient';
        state.currentPeriod = options.defaultPeriod || 24;
        state.normalizeByCycle = options.normalizeByCycle || false;

        renderUI();
        bindEvents();

        if (options.autoLoad !== false) {
            loadComparison(state.currentPeriod);
            loadTrend(state.currentMetric, state.currentPeriod, state.normalizeByCycle);
        }

        return {
            container: state.container,
            kpiCanvas: state.kpiCanvas,
            trendCanvas: state.trendCanvas
        };
    }

    function renderUI() {
        state.container.innerHTML = `
            <div class="mf-compare">
                <div class="mf-controls">
                    <label class="mf-control-label">
                        <span>指标:</span>
                        <select class="mf-select" id="mfMetricSelect">
                            ${METRIC_OPTIONS.map(m =>
                                `<option value="${m.value}" ${m.value === state.currentMetric ? 'selected' : ''}>${m.label}</option>`
                            ).join('')}
                        </select>
                    </label>
                    <label class="mf-control-label">
                        <span>时段:</span>
                        <select class="mf-select" id="mfPeriodSelect">
                            ${PERIOD_OPTIONS.map(p =>
                                `<option value="${p.value}" ${p.value === state.currentPeriod ? 'selected' : ''}>${p.label}</option>`
                            ).join('')}
                        </select>
                    </label>
                    <label class="mf-control-label mf-toggle-label">
                        <span>生产周期归一化:</span>
                        <label class="mf-switch">
                            <input type="checkbox" id="mfNormalizeToggle" ${state.normalizeByCycle ? 'checked' : ''}>
                            <span class="mf-slider"></span>
                        </label>
                    </label>
                    <button class="mf-btn mf-btn-primary" id="mfRefreshBtn">
                        <span class="mf-btn-icon">↻</span> 刷新
                    </button>
                </div>
                <div class="mf-cycle-info" id="mfCycleInfo" style="display:none;"></div>
                <div class="mf-charts">
                    <div class="mf-chart-card">
                        <h4 class="mf-chart-title">📊 KPI 柱状图对比</h4>
                        <div class="mf-legend" id="mfKpiLegend"></div>
                        <canvas class="mf-canvas" id="mfKpiCanvas" width="500" height="300"></canvas>
                    </div>
                    <div class="mf-chart-card">
                        <h4 class="mf-chart-title">📈 趋势折线图对比</h4>
                        <div class="mf-legend" id="mfTrendLegend"></div>
                        <canvas class="mf-canvas" id="mfTrendCanvas" width="500" height="300"></canvas>
                    </div>
                </div>
            </div>
        `;

        state.kpiCanvas = state.container.querySelector('#mfKpiCanvas');
        state.trendCanvas = state.container.querySelector('#mfTrendCanvas');
        state.kpiCtx = state.kpiCanvas.getContext('2d');
        state.trendCtx = state.trendCanvas.getContext('2d');

        setupCanvasRetina(state.kpiCanvas, state.kpiCtx);
        setupCanvasRetina(state.trendCanvas, state.trendCtx);

        renderLegend();
    }

    function setupCanvasRetina(canvas, ctx) {
        const dpr = window.devicePixelRatio || 1;
        const rect = canvas.getBoundingClientRect();
        canvas.width = rect.width * dpr;
        canvas.height = rect.height * dpr;
        ctx.scale(dpr, dpr);
        canvas.style.width = rect.width + 'px';
        canvas.style.height = rect.height + 'px';
    }

    function renderLegend() {
        const legendHtml = FURNACES.map(fid => `
            <span class="mf-legend-item">
                <span class="mf-legend-color" style="background:${FURNACE_COLORS[fid]}"></span>
                <span class="mf-legend-text">${fid}</span>
            </span>
        `).join('');

        const kpiLegend = state.container.querySelector('#mfKpiLegend');
        const trendLegend = state.container.querySelector('#mfTrendLegend');
        if (kpiLegend) kpiLegend.innerHTML = legendHtml;
        if (trendLegend) trendLegend.innerHTML = legendHtml;
    }

    function bindEvents() {
        const refreshBtn = state.container.querySelector('#mfRefreshBtn');
        const metricSelect = state.container.querySelector('#mfMetricSelect');
        const periodSelect = state.container.querySelector('#mfPeriodSelect');
        const normalizeToggle = state.container.querySelector('#mfNormalizeToggle');

        state.boundRefreshHandler = handleRefresh;
        state.boundMetricChangeHandler = handleMetricChange;
        state.boundPeriodChangeHandler = handlePeriodChange;
        state.boundNormalizeChangeHandler = handleNormalizeChange;

        refreshBtn.addEventListener('click', state.boundRefreshHandler);
        metricSelect.addEventListener('change', state.boundMetricChangeHandler);
        periodSelect.addEventListener('change', state.boundPeriodChangeHandler);
        normalizeToggle.addEventListener('change', state.boundNormalizeChangeHandler);
    }

    function unbindEvents() {
        if (!state.container) return;

        const refreshBtn = state.container.querySelector('#mfRefreshBtn');
        const metricSelect = state.container.querySelector('#mfMetricSelect');
        const periodSelect = state.container.querySelector('#mfPeriodSelect');
        const normalizeToggle = state.container.querySelector('#mfNormalizeToggle');

        if (refreshBtn && state.boundRefreshHandler) {
            refreshBtn.removeEventListener('click', state.boundRefreshHandler);
        }
        if (metricSelect && state.boundMetricChangeHandler) {
            metricSelect.removeEventListener('change', state.boundMetricChangeHandler);
        }
        if (periodSelect && state.boundPeriodChangeHandler) {
            periodSelect.removeEventListener('change', state.boundPeriodChangeHandler);
        }
        if (normalizeToggle && state.boundNormalizeChangeHandler) {
            normalizeToggle.removeEventListener('change', state.boundNormalizeChangeHandler);
        }
    }

    function handleRefresh() {
        showLoading();
        Promise.all([
            loadComparison(state.currentPeriod),
            loadTrend(state.currentMetric, state.currentPeriod, state.normalizeByCycle)
        ]).catch(e => {
            console.error('[MultiFurnaceCompare] 刷新失败:', e);
            showError('数据加载失败，请稍后重试');
        }).finally(() => {
            hideLoading();
        });
    }

    function handleMetricChange(e) {
        state.currentMetric = e.target.value;
        loadTrend(state.currentMetric, state.currentPeriod, state.normalizeByCycle);
    }

    function handlePeriodChange(e) {
        state.currentPeriod = parseInt(e.target.value, 10) || 24;
        showLoading();
        Promise.all([
            loadComparison(state.currentPeriod),
            loadTrend(state.currentMetric, state.currentPeriod, state.normalizeByCycle)
        ]).catch(e => {
            console.error('[MultiFurnaceCompare] 时段切换失败:', e);
            showError('数据加载失败，请稍后重试');
        }).finally(() => {
            hideLoading();
        });
    }

    function handleNormalizeChange(e) {
        state.normalizeByCycle = e.target.checked;
        loadTrend(state.currentMetric, state.currentPeriod, state.normalizeByCycle);
    }

    async function loadComparison(period) {
        try {
            const url = `${state.apiBase}/comparison?period=${encodeURIComponent(period)}`;
            const response = await fetch(url);

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const data = await response.json();
            state.currentKpiData = data;
            renderKPIs(data);
            return data;
        } catch (e) {
            console.error('[MultiFurnaceCompare] loadComparison error:', e);
            showError(`KPI 数据加载失败: ${e.message}`);
            throw e;
        }
    }

    async function loadTrend(metric, hours, normalizeByCycle) {
        try {
            const params = new URLSearchParams({
                metric: metric,
                hours: hours,
                normalize_by_cycle: normalizeByCycle ? 'true' : 'false'
            });
            const url = `${state.apiBase}/comparison/trend?${params.toString()}`;
            const response = await fetch(url);

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }

            const data = await response.json();
            state.currentTrendData = data;
            renderTrend(data);
            renderCycleInfo(data);
            return data;
        } catch (e) {
            console.error('[MultiFurnaceCompare] loadTrend error:', e);
            showError(`趋势数据加载失败: ${e.message}`);
            throw e;
        }
    }

    function renderCycleInfo(data) {
        const cycleInfoEl = state.container.querySelector('#mfCycleInfo');
        if (!cycleInfoEl) return;

        if (!data || !data.production_cycles || Object.keys(data.production_cycles).length === 0) {
            cycleInfoEl.style.display = 'none';
            return;
        }

        const cycles = data.production_cycles;
        const normApplied = data.cycle_normalization_applied;

        let html = `
            <div class="mf-cycle-info-header">
                <span class="mf-cycle-title">🔄 生产周期检测</span>
                ${normApplied ? '<span class="mf-cycle-badge mf-cycle-badge-on">归一化已启用</span>' : '<span class="mf-cycle-badge mf-cycle-badge-off">归一化已关闭</span>'}
            </div>
            <div class="mf-cycle-list">
        `;

        FURNACES.forEach(fid => {
            const info = cycles[fid];
            if (info) {
                html += `
                    <div class="mf-cycle-item">
                        <span class="mf-cycle-furnace" style="color:${FURNACE_COLORS[fid]}">${fid}</span>
                        <span class="mf-cycle-detail">周期: ${info.detected_cycle_minutes?.toFixed(1) || '--'} 分钟</span>
                        <span class="mf-cycle-detail">峰值数: ${info.peak_count || '--'}</span>
                    </div>
                `;
            }
        });

        html += '</div>';
        cycleInfoEl.innerHTML = html;
        cycleInfoEl.style.display = 'block';
    }

    function renderKPIs(data) {
        if (!state.kpiCtx || !state.kpiCanvas) return;

        const ctx = state.kpiCtx;
        const canvas = state.kpiCanvas;
        const rect = canvas.getBoundingClientRect();

        ctx.clearRect(0, 0, rect.width, rect.height);

        if (!data || !data.furnaces) {
            drawEmptyState(ctx, rect, '暂无KPI数据');
            return;
        }

        const furnaces = data.furnaces;
        const metric = state.currentMetric;
        const values = FURNACES.map(f => furnaces[f]?.[metric] ?? null);

        const validValues = values.filter(v => v !== null && !isNaN(v));
        if (validValues.length === 0) {
            drawEmptyState(ctx, rect, '当前指标暂无数据');
            return;
        }

        const padLeft = 60;
        const padRight = 20;
        const padTop = 30;
        const padBottom = 60;
        const chartW = rect.width - padLeft - padRight;
        const chartH = rect.height - padTop - padBottom;

        const maxVal = Math.max(...validValues) * 1.2;
        const minVal = Math.min(0, Math.min(...validValues) * 0.1);
        const valRange = maxVal - minVal || 1;

        drawAxes(ctx, padLeft, padTop, chartW, chartH, minVal, maxVal, 4);

        const barGroupWidth = chartW / FURNACES.length;
        const barWidth = barGroupWidth * 0.6;

        const best = findBestPerformer(data, metric);

        FURNACES.forEach((fid, i) => {
            const val = values[i];
            if (val === null || isNaN(val)) {
                const x = padLeft + i * barGroupWidth + barGroupWidth / 2;
                const y = padTop + chartH / 2;
                ctx.fillStyle = '#888';
                ctx.font = '11px Microsoft YaHei';
                ctx.textAlign = 'center';
                ctx.fillText('--', x, y);
                return;
            }

            const barH = ((val - minVal) / valRange) * chartH;
            const x = padLeft + i * barGroupWidth + (barGroupWidth - barWidth) / 2;
            const y = padTop + chartH - barH;

            const isBest = best && best.furnace_id === fid;

            ctx.fillStyle = FURNACE_COLORS[fid];
            ctx.beginPath();
            if (typeof ctx.roundRect === 'function') {
                ctx.roundRect(x, y, barWidth, barH, [4, 4, 0, 0]);
            } else {
                ctx.rect(x, y, barWidth, barH);
            }
            ctx.fill();

            if (isBest) {
                ctx.strokeStyle = '#FFD700';
                ctx.lineWidth = 2;
                ctx.stroke();
            }

            ctx.fillStyle = '#fff';
            ctx.font = '11px Microsoft YaHei';
            ctx.textAlign = 'center';
            ctx.fillText(val.toFixed(2), x + barWidth / 2, y - 5);

            ctx.fillStyle = '#ccc';
            ctx.font = '12px Microsoft YaHei';
            ctx.fillText(fid, x + barWidth / 2, padTop + chartH + 15);
        });

        ctx.fillStyle = '#aaa';
        ctx.font = '12px Microsoft YaHei';
        ctx.textAlign = 'center';
        ctx.fillText(METRIC_NAMES[metric] || metric, rect.width / 2, padTop + chartH + 40);
    }

    function renderTrend(data) {
        if (!state.trendCtx || !state.trendCanvas) return;

        const ctx = state.trendCtx;
        const canvas = state.trendCanvas;
        const rect = canvas.getBoundingClientRect();

        ctx.clearRect(0, 0, rect.width, rect.height);

        const trend = data?.trend || [];
        if (trend.length < 2) {
            drawEmptyState(ctx, rect, '暂无趋势数据');
            return;
        }

        const padLeft = 60;
        const padRight = 20;
        const padTop = 30;
        const padBottom = 50;
        const chartW = rect.width - padLeft - padRight;
        const chartH = rect.height - padTop - padBottom;

        let minVal = Infinity;
        let maxVal = -Infinity;
        trend.forEach(p => {
            FURNACES.forEach(f => {
                if (p[f] != null && !isNaN(p[f])) {
                    minVal = Math.min(minVal, p[f]);
                    maxVal = Math.max(maxVal, p[f]);
                }
            });
        });

        if (minVal === Infinity || maxVal === -Infinity) {
            drawEmptyState(ctx, rect, '当前指标暂无数据');
            return;
        }

        const range = (maxVal - minVal) || 1;
        minVal -= range * 0.05;
        maxVal += range * 0.05;
        const valRange = maxVal - minVal;

        drawAxes(ctx, padLeft, padTop, chartW, chartH, minVal, maxVal, 4);

        FURNACES.forEach(fid => {
            ctx.strokeStyle = FURNACE_COLORS[fid];
            ctx.lineWidth = 2;
            ctx.beginPath();

            let started = false;
            let lastX = 0, lastY = 0;
            trend.forEach((p, i) => {
                if (p[fid] == null || isNaN(p[fid])) return;
                const x = padLeft + (i / (trend.length - 1)) * chartW;
                const y = padTop + chartH - ((p[fid] - minVal) / valRange) * chartH;
                if (!started) {
                    ctx.moveTo(x, y);
                    started = true;
                } else {
                    ctx.lineTo(x, y);
                }
                lastX = x;
                lastY = y;
            });
            ctx.stroke();

            if (started) {
                ctx.fillStyle = FURNACE_COLORS[fid];
                ctx.beginPath();
                ctx.arc(lastX, lastY, 4, 0, Math.PI * 2);
                ctx.fill();
            }
        });

        if (trend.length >= 2) {
            const firstTime = formatTimeLabel(trend[0].time);
            const lastTime = formatTimeLabel(trend[trend.length - 1].time);

            ctx.fillStyle = '#888';
            ctx.font = '10px Microsoft YaHei';
            ctx.textAlign = 'left';
            ctx.fillText(firstTime, padLeft, padTop + chartH + 15);
            ctx.textAlign = 'right';
            ctx.fillText(lastTime, padLeft + chartW, padTop + chartH + 15);
        }

        const metricLabel = METRIC_NAMES[data.metric] || data.metric;
        const hoursLabel = PERIOD_OPTIONS.find(p => p.value === data.hours)?.label || `${data.hours}小时`;
        ctx.fillStyle = '#aaa';
        ctx.font = '12px Microsoft YaHei';
        ctx.textAlign = 'center';
        ctx.fillText(`${metricLabel} - ${hoursLabel}趋势`, rect.width / 2, padTop - 5);
    }

    function drawAxes(ctx, padLeft, padTop, chartW, chartH, minVal, maxVal, ticks) {
        ctx.strokeStyle = '#555';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft, padTop);
        ctx.lineTo(padLeft, padTop + chartH);
        ctx.lineTo(padLeft + chartW, padTop + chartH);
        ctx.stroke();

        for (let i = 0; i <= ticks; i++) {
            const y = padTop + chartH - (i / ticks) * chartH;
            const val = (minVal + (maxVal - minVal) * i / ticks).toFixed(1);
            ctx.strokeStyle = '#333';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(padLeft, y);
            ctx.lineTo(padLeft + chartW, y);
            ctx.stroke();
            ctx.fillStyle = '#888';
            ctx.font = '10px Microsoft YaHei';
            ctx.textAlign = 'right';
            ctx.fillText(val, padLeft - 5, y + 4);
        }
    }

    function drawEmptyState(ctx, rect, message) {
        ctx.fillStyle = '#888';
        ctx.font = '14px Microsoft YaHei';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(message, rect.width / 2, rect.height / 2);
        ctx.textBaseline = 'alphabetic';
    }

    function findBestPerformer(data, metric) {
        if (!data || !data.best_performers) return null;
        return data.best_performers[metric] || null;
    }

    function formatTimeLabel(timeStr) {
        if (!timeStr) return '';
        try {
            const d = new Date(timeStr);
            if (isNaN(d.getTime())) return timeStr;
            const month = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            const hours = String(d.getHours()).padStart(2, '0');
            const minutes = String(d.getMinutes()).padStart(2, '0');
            return `${month}-${day} ${hours}:${minutes}`;
        } catch (e) {
            return timeStr;
        }
    }

    function showLoading() {
        const refreshBtn = state.container?.querySelector('#mfRefreshBtn');
        if (refreshBtn) {
            refreshBtn.classList.add('mf-loading');
            refreshBtn.disabled = true;
        }
    }

    function hideLoading() {
        const refreshBtn = state.container?.querySelector('#mfRefreshBtn');
        if (refreshBtn) {
            refreshBtn.classList.remove('mf-loading');
            refreshBtn.disabled = false;
        }
    }

    function showError(message) {
        const existing = state.container?.querySelector('.mf-error');
        if (existing) existing.remove();

        if (!state.container) return;

        const errorEl = document.createElement('div');
        errorEl.className = 'mf-error';
        errorEl.innerHTML = `
            <span class="mf-error-icon">⚠</span>
            <span class="mf-error-text">${message}</span>
            <button class="mf-error-close">×</button>
        `;
        state.container.appendChild(errorEl);

        const closeBtn = errorEl.querySelector('.mf-error-close');
        closeBtn.addEventListener('click', () => errorEl.remove());

        setTimeout(() => errorEl.remove(), 5000);
    }

    function destroy() {
        unbindEvents();

        if (state.kpiCtx) state.kpiCtx.clearRect(0, 0, state.kpiCanvas.width, state.kpiCanvas.height);
        if (state.trendCtx) state.trendCtx.clearRect(0, 0, state.trendCanvas.width, state.trendCanvas.height);

        if (state.container) {
            state.container.innerHTML = '';
        }

        state = {
            container: null,
            apiBase: DEFAULT_API_BASE,
            currentMetric: 'utilization_coefficient',
            currentPeriod: 24,
            normalizeByCycle: false,
            kpiCanvas: null,
            trendCanvas: null,
            kpiCtx: null,
            trendCtx: null,
            currentKpiData: null,
            currentTrendData: null,
            boundRefreshHandler: null,
            boundMetricChangeHandler: null,
            boundPeriodChangeHandler: null,
            boundNormalizeChangeHandler: null
        };
    }

    const MultiFurnaceCompare = {
        init: init,
        loadComparison: loadComparison,
        loadTrend: loadTrend,
        renderKPIs: renderKPIs,
        renderTrend: renderTrend,
        destroy: destroy
    };

    if (typeof window !== 'undefined') {
        window.MultiFurnaceCompare = MultiFurnaceCompare;
    }

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = MultiFurnaceCompare;
    }

    const styleId = 'mf-compare-style';
    if (!document.getElementById(styleId)) {
        const style = document.createElement('style');
        style.id = styleId;
        style.textContent = `
            .mf-compare {
                background: rgba(0,0,0,0.2);
                border-radius: 10px;
                padding: 20px;
                font-family: 'Microsoft YaHei', Arial, sans-serif;
                color: #fff;
            }
            .mf-controls {
                display: flex;
                gap: 15px;
                align-items: center;
                margin-bottom: 15px;
                flex-wrap: wrap;
            }
            .mf-control-label {
                font-size: 13px;
                color: #aaa;
                display: flex;
                align-items: center;
                gap: 5px;
            }
            .mf-select {
                background: rgba(255,255,255,0.1);
                color: #fff;
                border: 1px solid rgba(255,255,255,0.2);
                padding: 6px 10px;
                border-radius: 5px;
                font-size: 13px;
            }
            .mf-select:focus {
                outline: none;
                border-color: #3498db;
            }
            .mf-toggle-label {
                gap: 8px;
            }
            .mf-switch {
                position: relative;
                display: inline-block;
                width: 44px;
                height: 22px;
            }
            .mf-switch input {
                opacity: 0;
                width: 0;
                height: 0;
            }
            .mf-slider {
                position: absolute;
                cursor: pointer;
                top: 0;
                left: 0;
                right: 0;
                bottom: 0;
                background-color: rgba(255,255,255,0.1);
                transition: .3s;
                border-radius: 22px;
                border: 1px solid rgba(255,255,255,0.2);
            }
            .mf-slider:before {
                position: absolute;
                content: "";
                height: 16px;
                width: 16px;
                left: 2px;
                bottom: 2px;
                background-color: #888;
                transition: .3s;
                border-radius: 50%;
            }
            .mf-switch input:checked + .mf-slider {
                background-color: rgba(52, 152, 219, 0.5);
                border-color: #3498db;
            }
            .mf-switch input:checked + .mf-slider:before {
                transform: translateX(22px);
                background-color: #3498db;
            }
            .mf-btn {
                padding: 8px 16px;
                border: none;
                border-radius: 5px;
                cursor: pointer;
                font-size: 13px;
                font-family: 'Microsoft YaHei', Arial, sans-serif;
                transition: all 0.3s;
                display: inline-flex;
                align-items: center;
                gap: 5px;
            }
            .mf-btn-primary {
                background: #3498db;
                color: #fff;
            }
            .mf-btn-primary:hover:not(:disabled) {
                background: #2980b9;
            }
            .mf-btn:disabled {
                opacity: 0.6;
                cursor: not-allowed;
            }
            .mf-btn-icon {
                display: inline-block;
                transition: transform 0.3s;
            }
            .mf-loading .mf-btn-icon {
                animation: mf-spin 1s linear infinite;
            }
            @keyframes mf-spin {
                from { transform: rotate(0deg); }
                to { transform: rotate(360deg); }
            }
            .mf-cycle-info {
                background: rgba(52, 152, 219, 0.1);
                border: 1px solid rgba(52, 152, 219, 0.3);
                border-radius: 8px;
                padding: 12px;
                margin-bottom: 15px;
            }
            .mf-cycle-info-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 8px;
            }
            .mf-cycle-title {
                font-size: 14px;
                font-weight: bold;
                color: #3498db;
            }
            .mf-cycle-badge {
                padding: 3px 10px;
                border-radius: 12px;
                font-size: 11px;
                font-weight: bold;
            }
            .mf-cycle-badge-on {
                background: rgba(39, 174, 96, 0.3);
                color: #27ae60;
            }
            .mf-cycle-badge-off {
                background: rgba(127, 140, 141, 0.3);
                color: #7f8c8d;
            }
            .mf-cycle-list {
                display: flex;
                gap: 20px;
                flex-wrap: wrap;
            }
            .mf-cycle-item {
                display: flex;
                align-items: center;
                gap: 10px;
                font-size: 12px;
            }
            .mf-cycle-furnace {
                font-weight: bold;
                min-width: 35px;
            }
            .mf-cycle-detail {
                color: #aaa;
            }
            .mf-charts {
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 20px;
            }
            @media (max-width: 900px) {
                .mf-charts {
                    grid-template-columns: 1fr;
                }
            }
            .mf-chart-card {
                background: rgba(255,255,255,0.05);
                border-radius: 10px;
                padding: 15px;
            }
            .mf-chart-title {
                margin-bottom: 10px;
                font-size: 14px;
                color: #aaa;
            }
            .mf-legend {
                display: flex;
                gap: 15px;
                margin-bottom: 10px;
                flex-wrap: wrap;
            }
            .mf-legend-item {
                display: flex;
                align-items: center;
                gap: 5px;
                font-size: 12px;
            }
            .mf-legend-color {
                width: 15px;
                height: 10px;
                border-radius: 2px;
            }
            .mf-legend-text {
                color: #ccc;
            }
            .mf-canvas {
                width: 100%;
                background: rgba(0,0,0,0.2);
                border-radius: 5px;
                display: block;
            }
            .mf-error {
                position: relative;
                background: rgba(231, 76, 60, 0.15);
                border: 1px solid rgba(231, 76, 60, 0.3);
                border-radius: 8px;
                padding: 12px 15px;
                margin-top: 10px;
                color: #e74c3c;
                font-size: 13px;
                display: flex;
                align-items: center;
                gap: 10px;
            }
            .mf-error-icon {
                font-size: 16px;
            }
            .mf-error-text {
                flex: 1;
            }
            .mf-error-close {
                background: none;
                border: none;
                color: #e74c3c;
                font-size: 18px;
                cursor: pointer;
                padding: 0;
                line-height: 1;
            }
            .mf-error-close:hover {
                opacity: 0.8;
            }
        `;
        document.head.appendChild(style);
    }

    return MultiFurnaceCompare;
})();
