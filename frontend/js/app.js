const App = (function() {
    const API_BASE = 'http://localhost:8000/api';
    const FURNACES = ['BF1', 'BF2', 'BF3', 'BF4'];
    
    let currentFurnace = null;
    let furnaceData = {};
    let selectedSensor = null;
    let refreshInterval = null;
    let currentTab = 'monitor';
    
    async function init() {
        const furnaces = await loadFurnaces();
        
        ThumbnailManager.drawAllThumbnails(
            furnaces,
            'thumbnailsCanvas',
            'thumbnailsContainer',
            furnaceData,
            onFurnaceSelected
        );
        
        furnaces.forEach(furnace => {
            loadFurnaceData(furnace);
        });
        
        PredictionPanel.init();
        ComparisonView.init();
        
        refreshInterval = setInterval(refreshAllData, 10000);
        console.log('[App] Initialized successfully');
    }
    
    async function loadFurnaces() {
        try {
            const response = await fetch(`${API_BASE}/furnaces`);
            const data = await response.json();
            return data.furnaces;
        } catch (error) {
            console.error('[App] Failed to load furnaces:', error);
            return FURNACES;
        }
    }
    
    async function loadFurnaceData(furnaceId) {
        try {
            const [currentRes, diagnosisRes] = await Promise.all([
                fetch(`${API_BASE}/furnace/${furnaceId}/current`),
                fetch(`${API_BASE}/furnace/${furnaceId}/diagnosis`)
            ]);
            
            const currentData = await currentRes.json();
            const diagnosisData = await diagnosisRes.json();
            
            furnaceData[furnaceId] = {
                sensors: currentData.sensors,
                diagnosis: diagnosisData
            };
            
            ThumbnailManager.setFurnaceData(furnaceData);
            ThumbnailManager.updateThumbnailStatus(furnaceId, diagnosisData);
            
            if (currentFurnace === furnaceId) {
                updateMainView();
            }
        } catch (error) {
            console.error(`[App] Failed to load data for ${furnaceId}:`, error);
        }
    }
    
    function onFurnaceSelected(furnaceId) {
        currentFurnace = furnaceId;
        selectedSensor = null;
        
        document.getElementById('thumbnailsView').style.display = 'none';
        document.getElementById('mainView').classList.add('active');
        document.getElementById('sensorDetail').classList.remove('active');
        
        updateMainView();
        loadAlerts(furnaceId);
        
        PredictionPanel.setFurnace(furnaceId);
        BlowdownManager.setFurnace(furnaceId);
    }
    
    function switchTab(tabName) {
        currentTab = tabName;
        
        const tabs = ['monitor', 'prediction', 'blowdown', 'comparison'];
        tabs.forEach(t => {
            const el = document.getElementById(t + 'Tab');
            if (el) el.style.display = t === tabName ? 'block' : 'none';
        });
        
        document.querySelectorAll('.tab-btn').forEach(btn => {
            btn.classList.remove('active');
        });
        const tabMap = {monitor: 0, prediction: 1, blowdown: 2, comparison: 3};
        const btns = document.querySelectorAll('.tab-btn');
        if (btns[tabMap[tabName]]) btns[tabMap[tabName]].classList.add('active');
        
        if (tabName === 'comparison') {
            ComparisonView.loadComparison();
        }
    }
    
    function showThumbnails() {
        currentFurnace = null;
        selectedSensor = null;
        
        ThumbnailManager.clearCurrentFurnace();
        
        document.getElementById('thumbnailsView').style.display = 'block';
        document.getElementById('mainView').classList.remove('active');
        document.getElementById('sensorDetail').classList.remove('active');
    }
    
    function updateMainView() {
        if (!currentFurnace || !furnaceData[currentFurnace]) return;
        
        const data = furnaceData[currentFurnace];
        const diagnosis = data.diagnosis;
        
        document.getElementById('furnaceName').textContent = `${currentFurnace} 实时监控`;
        
        const header = document.getElementById('diagnosisHeader');
        const colors = {
            normal: 'linear-gradient(135deg, #27ae60, #2ecc71)',
            hanging: 'linear-gradient(135deg, #f39c12, #e67e22)',
            slip: 'linear-gradient(135deg, #e67e22, #d35400)',
            channeling: 'linear-gradient(135deg, #c0392b, #e74c3c)'
        };
        header.style.background = colors[diagnosis.condition] || colors.normal;
        
        const conditionEl = document.getElementById('conditionDisplay');
        conditionEl.className = `status-badge status-${diagnosis.condition}`;
        conditionEl.textContent = diagnosis.condition_cn;
        
        document.getElementById('scoreTuyere').textContent = 
            diagnosis.scores?.tuyere_temp_distribution ?? '--';
        document.getElementById('scorePressure').textContent = 
            diagnosis.scores?.shaft_pressure_gradient ?? '--';
        document.getElementById('scoreGas').textContent = 
            diagnosis.scores?.gas_utilization ?? '--';
        document.getElementById('scoreHmt').textContent = 
            diagnosis.scores?.hot_metal_temp ?? '--';
        
        FurnaceProfile.drawFurnaceCanvas(
            'furnaceCanvas',
            currentFurnace,
            furnaceData[currentFurnace],
            showSensorDetail
        );
    }
    
    async function showSensorDetail(sensor) {
        selectedSensor = sensor;
        const panel = document.getElementById('sensorDetail');
        panel.classList.add('active');
        
        document.getElementById('sensorTitle').textContent = `传感器: ${sensor.sensor_id}`;
        document.getElementById('detailSensorId').textContent = sensor.sensor_id;
        document.getElementById('detailLocation').textContent = 
            FurnaceProfile.getLocationName(sensor.location);
        document.getElementById('detailType').textContent = 
            FurnaceProfile.getTypeName(sensor.type);
        document.getElementById('detailValue').textContent = sensor.value.toFixed(2);
        
        try {
            const response = await fetch(
                `${API_BASE}/furnace/${currentFurnace}/history?sensor_id=${sensor.sensor_id}&hours=1`
            );
            const data = await response.json();
            
            let predictions = null;
            if (sensor.type === 'temperature') {
                try {
                    const predResp = await fetch(
                        `${API_BASE}/furnace/${currentFurnace}/temperature-prediction?location=${sensor.location}&forecast_minutes=60`
                    );
                    const predData = await predResp.json();
                    if (predData.status === 'success' && predData.predictions) {
                        predictions = predData.predictions;
                    }
                } catch(e) { /* ignore prediction errors */ }
            }
            
            FurnaceProfile.drawTrendChart(
                'trendCanvas',
                data.history[sensor.sensor_id] || [],
                sensor.type,
                predictions
            );
        } catch (error) {
            console.error('[App] Failed to load history:', error);
        }
    }
    
    async function loadAlerts(furnaceId) {
        try {
            const response = await fetch(
                `${API_BASE}/alerts?furnace_id=${furnaceId}&limit=20`
            );
            const data = await response.json();
            renderAlerts(data.alerts);
        } catch (error) {
            console.error('[App] Failed to load alerts:', error);
        }
    }
    
    function renderAlerts(alerts) {
        const container = document.getElementById('alertsList');
        
        if (!alerts || alerts.length === 0) {
            container.innerHTML = 
                '<div style="text-align: center; color: #888; padding: 20px;">暂无告警</div>';
            return;
        }
        
        container.innerHTML = alerts.map(alert => `
            <div class="alert-item alert-${alert.level}">
                <div class="alert-time">
                    ${new Date(alert.timestamp).toLocaleString('zh-CN')}
                </div>
                <div class="alert-message">
                    【${alert.level_name}】${alert.message}
                </div>
            </div>
        `).join('');
    }
    
    async function refreshAllData() {
        for (const furnace of FURNACES) {
            await loadFurnaceData(furnace);
        }
        
        ThumbnailManager.refreshAllThumbnails(FURNACES, 'thumbnailsCanvas');
        
        if (currentFurnace) {
            loadAlerts(currentFurnace);
        }
    }
    
    function cleanup() {
        if (refreshInterval) {
            clearInterval(refreshInterval);
            refreshInterval = null;
        }
    }
    
    document.addEventListener('DOMContentLoaded', init);
    window.addEventListener('beforeunload', cleanup);
    
    return {
        init,
        showThumbnails,
        switchTab,
        refreshAllData,
        getCurrentFurnace: () => currentFurnace,
        getFurnaceData: () => furnaceData
    };
})();
