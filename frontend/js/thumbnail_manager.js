const ThumbnailManager = (function() {
    let currentFurnace = null;
    let furnaceData = {};
    let onFurnaceSelect = null;
    const furnaces = ['BF1', 'BF2', 'BF3', 'BF4'];
    
    function seededRandom(seed) {
        const x = Math.sin(seed) * 10000;
        return x - Math.floor(x);
    }
    
    function generateThumbnailSensorPositions(furnaceIndex, offsetX, scale, centerX, centerY) {
        const positions = [];
        const locations = ['shaft', 'hearth', 'tuyere', 'taphole'];
        
        for (let i = 0; i < 20; i++) {
            const location = locations[i % locations.length];
            const seed = furnaceIndex * 100 + i;
            
            let x, y;
            switch(location) {
                case 'shaft':
                    x = centerX - 40 * scale + seededRandom(seed) * 80 * scale;
                    y = centerY - 40 + (i % 5) * 15 * scale;
                    break;
                case 'hearth':
                    x = centerX - 30 * scale + seededRandom(seed + 100) * 60 * scale;
                    y = centerY + 20 + (i % 3) * 10 * scale;
                    break;
                case 'tuyere':
                    x = centerX - 25 * scale + (i % 4) * 15 * scale;
                    y = centerY;
                    break;
                case 'taphole':
                    x = centerX - 15 * scale + (i % 2) * 10 * scale;
                    y = centerY + 35;
                    break;
            }
            
            positions.push({ x: x, y: y });
        }
        return positions;
    }
    
    function getSensorStatus(value, type) {
        const NORMAL_RANGES = {
            temperature: { min: 1500, max: 1600 },
            pressure: { min: 150, max: 250 },
            flow: { min: 800, max: 1200 },
            co: { min: 20, max: 30 },
            co2: { min: 10, max: 20 }
        };
        
        const range = NORMAL_RANGES[type];
        if (!range) return 'normal';
        
        const avg = (range.min + range.max) / 2;
        const deviation = Math.abs(value - avg) / avg;
        
        if (deviation <= 0.1) return 'normal';
        if (deviation <= 0.2) return 'warning';
        return 'danger';
    }
    
    function getStatusColor(status) {
        switch(status) {
            case 'normal': return '#27ae60';
            case 'warning': return '#f1c40f';
            case 'danger': return '#e74c3c';
            default: return '#888';
        }
    }
    
    function drawSingleFurnace(ctx, offsetX, furnaceData, furnaceIndex) {
        const scale = 0.7;
        const centerX = 100 * scale + offsetX;
        const centerY = 75;
        
        ctx.fillStyle = '#4a4a4a';
        ctx.beginPath();
        ctx.moveTo(centerX - 60 * scale, centerY - 55);
        ctx.lineTo(centerX + 60 * scale, centerY - 55);
        ctx.lineTo(centerX + 70 * scale, centerY - 25);
        ctx.lineTo(centerX + 80 * scale, centerY + 25);
        ctx.lineTo(centerX + 70 * scale, centerY + 55);
        ctx.lineTo(centerX - 70 * scale, centerY + 55);
        ctx.lineTo(centerX - 80 * scale, centerY + 25);
        ctx.lineTo(centerX - 70 * scale, centerY - 25);
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = '#666';
        ctx.lineWidth = 2;
        ctx.stroke();
        
        ctx.fillStyle = '#ff6b35';
        ctx.fillRect(centerX - 40 * scale, centerY + 5, 80 * scale, 20 * scale);
        
        if (furnaceData && furnaceData.sensors) {
            const sensors = furnaceData.sensors;
            const positions = generateThumbnailSensorPositions(furnaceIndex, offsetX, scale, centerX, centerY);
            
            positions.forEach((pos, idx) => {
                const sensor = sensors.find(s => s.sensor_id === `BF${furnaceIndex + 1}_S${String(idx).padStart(3, '0')}`);
                if (!sensor) return;
                
                const status = getSensorStatus(sensor.value, sensor.type);
                const color = getStatusColor(status);
                
                ctx.beginPath();
                ctx.arc(pos.x, pos.y, 4, 0, Math.PI * 2);
                ctx.fillStyle = color;
                ctx.fill();
                ctx.strokeStyle = '#fff';
                ctx.lineWidth = 1;
                ctx.stroke();
            });
        }
    }
    
    function drawAllThumbnails(furnaceList, canvasId, containerId, dataStore, selectCallback) {
        furnaceData = dataStore;
        onFurnaceSelect = selectCallback;
        furnaces.forEach((f, i) => { if (!furnaceList.includes(f)) furnaceList.push(f); });
        
        const container = document.getElementById(containerId);
        if (!container) {
            console.error('Thumbnail container not found:', containerId);
            return;
        }
        
        container.innerHTML = furnaceList.map((furnace, index) => `
            <div class="thumbnail-wrapper" onclick="ThumbnailManager.selectFurnace('${furnace}')" data-index="${index}">
                <div class="furnace-title">${furnace}</div>
                <div class="thumbnail-canvas-container" data-index="${index}"></div>
                <div id="status-${furnace}" class="status-badge status-normal">顺行</div>
                <div class="time-info" id="time-${furnace}">--</div>
            </div>
        `).join('');
        
        const canvas = document.getElementById(canvasId);
        if (!canvas) {
            console.error('Thumbnail canvas not found:', canvasId);
            return;
        }
        
        canvas.style.width = '100%';
        canvas.style.height = '150px';
        
        renderCanvas(furnaceList, canvasId);
    }
    
    function renderCanvas(furnaceList, canvasId) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        
        const ctx = canvas.getContext('2d');
        
        const rect = canvas.getBoundingClientRect();
        canvas.width = rect.width || 800;
        canvas.height = 150;
        
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        
        const thumbnailWidth = canvas.width / 4;
        
        furnaceList.forEach((furnace, index) => {
            const offsetX = index * thumbnailWidth;
            
            ctx.save();
            ctx.beginPath();
            ctx.rect(offsetX, 0, thumbnailWidth, 150);
            ctx.clip();
            
            drawSingleFurnace(ctx, offsetX, furnaceData[furnace], index);
            
            ctx.restore();
        });
    }
    
    function refreshAllThumbnails(furnaceList, canvasId) {
        renderCanvas(furnaceList, canvasId);
    }
    
    function updateThumbnailStatus(furnaceId, diagnosis) {
        const statusEl = document.getElementById(`status-${furnaceId}`);
        const timeEl = document.getElementById(`time-${furnaceId}`);
        const wrapper = document.querySelector(`.thumbnail-wrapper[onclick*="${furnaceId}"]`);
        
        if (statusEl) {
            statusEl.className = `status-badge status-${diagnosis.condition}`;
            statusEl.textContent = diagnosis.condition_cn;
        }
        
        if (timeEl) {
            timeEl.textContent = new Date().toLocaleTimeString('zh-CN');
        }
        
        if (currentFurnace === furnaceId && wrapper) {
            wrapper.classList.add('active');
        }
    }
    
    function selectFurnace(furnaceId) {
        currentFurnace = furnaceId;
        
        document.querySelectorAll('.thumbnail-wrapper').forEach(el => {
            el.classList.remove('active');
            if (el.onclick && el.onclick.toString().includes(furnaceId)) {
                el.classList.add('active');
            }
        });
        
        if (onFurnaceSelect) {
            onFurnaceSelect(furnaceId);
        }
    }
    
    function setFurnaceData(data) {
        furnaceData = data;
    }
    
    function getCurrentFurnace() {
        return currentFurnace;
    }
    
    function clearCurrentFurnace() {
        currentFurnace = null;
        document.querySelectorAll('.thumbnail-wrapper').forEach(el => {
            el.classList.remove('active');
        });
    }
    
    return {
        drawAllThumbnails,
        refreshAllThumbnails,
        updateThumbnailStatus,
        selectFurnace,
        setFurnaceData,
        getCurrentFurnace,
        clearCurrentFurnace,
        drawSingleFurnace
    };
})();
