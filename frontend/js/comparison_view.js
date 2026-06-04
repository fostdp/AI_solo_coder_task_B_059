const ComparisonView = (function() {
    const API_BASE = 'http://localhost:8000/api';
    const FURNACES = ['BF1', 'BF2', 'BF3', 'BF4'];
    const FURNACE_COLORS = {
        'BF1': '#3498db', 'BF2': '#e74c3c', 'BF3': '#27ae60', 'BF4': '#f39c12'
    };

    const METRIC_NAMES = {
        'utilization_coefficient': '利用系数 (t/m³·d)',
        'coke_ratio': '焦比 (kg/t)',
        'fuel_ratio': '燃料比 (kg/t)',
        'gas_utilization': '煤气利用率 (%)',
        'avg_taphole_temp': '平均铁水温度 (℃)'
    };

    const PERIOD_OPTIONS = [
        {value: 'daily', label: '日趋势'},
        {value: 'monthly', label: '月趋势'}
    ];

    let currentMetric = 'utilization_coefficient';
    let currentHours = 24;

    async function loadComparison() {
        try {
            const [compResp, trendResp] = await Promise.all([
                fetch(`${API_BASE}/comparison?period=daily`),
                fetch(`${API_BASE}/comparison/trend?metric=${currentMetric}&hours=${currentHours}`)
            ]);
            const compData = await compResp.json();
            const trendData = await trendResp.json();
            renderBarChart(compData);
            renderTrendChart(trendData);
        } catch (e) {
            console.error('[ComparisonView] Load error:', e);
        }
    }

    function renderBarChart(data) {
        const canvas = document.getElementById('comparisonBarCanvas');
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const furnaces = data.furnaces || {};
        const metrics = Object.keys(METRIC_NAMES);

        const padLeft = 60;
        const padRight = 20;
        const padTop = 30;
        const padBottom = 60;
        const chartW = canvas.width - padLeft - padRight;
        const chartH = canvas.height - padTop - padBottom;

        const metric = currentMetric;
        const values = FURNACES.map(f => furnaces[f]?.[metric] || 0);
        const maxVal = Math.max(...values, 0.1) * 1.2;

        const barGroupWidth = chartW / FURNACES.length;
        const barWidth = barGroupWidth * 0.6;

        ctx.strokeStyle = '#555';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft, padTop);
        ctx.lineTo(padLeft, padTop + chartH);
        ctx.lineTo(padLeft + chartW, padTop + chartH);
        ctx.stroke();

        for (let i = 0; i <= 4; i++) {
            const y = padTop + chartH - (i / 4) * chartH;
            const val = (maxVal * i / 4).toFixed(1);
            ctx.strokeStyle = '#333';
            ctx.beginPath();
            ctx.moveTo(padLeft, y);
            ctx.lineTo(padLeft + chartW, y);
            ctx.stroke();
            ctx.fillStyle = '#888';
            ctx.font = '10px Microsoft YaHei';
            ctx.textAlign = 'right';
            ctx.fillText(val, padLeft - 5, y + 4);
        }

        const best = data.best_performers?.[metric];
        FURNACES.forEach((fid, i) => {
            const val = values[i];
            const barH = (val / maxVal) * chartH;
            const x = padLeft + i * barGroupWidth + (barGroupWidth - barWidth) / 2;
            const y = padTop + chartH - barH;

            const isBest = best && best.furnace_id === fid;

            ctx.fillStyle = FURNACE_COLORS[fid];
            ctx.beginPath();
            ctx.roundRect(x, y, barWidth, barH, [4, 4, 0, 0]);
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
        ctx.fillText(METRIC_NAMES[metric] || metric, canvas.width / 2, padTop + chartH + 40);
    }

    function renderTrendChart(data) {
        const canvas = document.getElementById('comparisonTrendCanvas');
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const trend = data.trend || [];
        if (trend.length < 2) {
            ctx.fillStyle = '#888';
            ctx.font = '14px Microsoft YaHei';
            ctx.fillText('暂无趋势数据', canvas.width / 2 - 50, canvas.height / 2);
            return;
        }

        const padLeft = 60;
        const padRight = 20;
        const padTop = 20;
        const padBottom = 50;
        const chartW = canvas.width - padLeft - padRight;
        const chartH = canvas.height - padTop - padBottom;

        let minVal = Infinity;
        let maxVal = -Infinity;
        trend.forEach(p => {
            FURNACES.forEach(f => {
                if (p[f] != null) {
                    minVal = Math.min(minVal, p[f]);
                    maxVal = Math.max(maxVal, p[f]);
                }
            });
        });
        if (minVal === Infinity) { minVal = 0; maxVal = 100; }
        const range = (maxVal - minVal) || 1;
        minVal -= range * 0.05;
        maxVal += range * 0.05;
        const valRange = maxVal - minVal;

        ctx.strokeStyle = '#555';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(padLeft, padTop);
        ctx.lineTo(padLeft, padTop + chartH);
        ctx.lineTo(padLeft + chartW, padTop + chartH);
        ctx.stroke();

        for (let i = 0; i <= 4; i++) {
            const y = padTop + chartH - (i / 4) * chartH;
            const val = (minVal + valRange * i / 4).toFixed(1);
            ctx.strokeStyle = '#333';
            ctx.beginPath();
            ctx.moveTo(padLeft, y);
            ctx.lineTo(padLeft + chartW, y);
            ctx.stroke();
            ctx.fillStyle = '#888';
            ctx.font = '10px Microsoft YaHei';
            ctx.textAlign = 'right';
            ctx.fillText(val, padLeft - 5, y + 4);
        }

        FURNACES.forEach(fid => {
            ctx.strokeStyle = FURNACE_COLORS[fid];
            ctx.lineWidth = 2;
            ctx.beginPath();

            let started = false;
            trend.forEach((p, i) => {
                if (p[fid] == null) return;
                const x = padLeft + (i / (trend.length - 1)) * chartW;
                const y = padTop + chartH - ((p[fid] - minVal) / valRange) * chartH;
                if (!started) { ctx.moveTo(x, y); started = true; }
                else ctx.lineTo(x, y);
            });
            ctx.stroke();
        });

        const legendY = padTop + chartH + 20;
        FURNACES.forEach((fid, i) => {
            const x = padLeft + i * 100;
            ctx.fillStyle = FURNACE_COLORS[fid];
            ctx.fillRect(x, legendY, 15, 10);
            ctx.fillStyle = '#ccc';
            ctx.font = '11px Microsoft YaHei';
            ctx.textAlign = 'left';
            ctx.fillText(fid, x + 20, legendY + 10);
        });

        ctx.fillStyle = '#aaa';
        ctx.font = '12px Microsoft YaHei';
        ctx.textAlign = 'center';
        ctx.fillText(`${METRIC_NAMES[data.metric] || data.metric} - ${currentHours}小时趋势`, canvas.width / 2, padTop - 5);
    }

    function init() {
        const metricSelect = document.getElementById('compMetricSelect');
        const hoursSelect = document.getElementById('compHoursSelect');
        const refreshBtn = document.getElementById('compRefreshBtn');

        if (metricSelect) {
            metricSelect.innerHTML = Object.entries(METRIC_NAMES).map(([k, v]) =>
                `<option value="${k}">${v}</option>`
            ).join('');
            metricSelect.addEventListener('change', () => {
                currentMetric = metricSelect.value;
                loadComparison();
            });
        }

        if (hoursSelect) {
            hoursSelect.addEventListener('change', () => {
                currentHours = parseInt(hoursSelect.value) || 24;
                loadComparison();
            });
        }

        if (refreshBtn) {
            refreshBtn.addEventListener('click', loadComparison);
        }
    }

    return { init, loadComparison };
})();
