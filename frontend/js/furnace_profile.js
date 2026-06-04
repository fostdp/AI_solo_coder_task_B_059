const FurnaceProfile = (function() {
    const LOCATION_NAMES = {
        'shaft': '炉身',
        'hearth': '炉缸',
        'tuyere': '风口',
        'taphole': '出铁口'
    };
    
    const TYPE_NAMES = {
        'temperature': '温度',
        'pressure': '压力',
        'flow': '流量',
        'co': 'CO',
        'co2': 'CO2'
    };
    
    const NORMAL_RANGES = {
        temperature: { min: 1500, max: 1600 },
        pressure: { min: 150, max: 250 },
        flow: { min: 800, max: 1200 },
        co: { min: 20, max: 30 },
        co2: { min: 10, max: 20 }
    };
    
    function seededRandom(seed) {
        const x = Math.sin(seed) * 10000;
        return x - Math.floor(x);
    }
    
    function generateSensorPositions() {
        const positions = [];
        const locations = ['shaft', 'hearth', 'tuyere', 'taphole'];
        const types = ['temperature', 'pressure', 'flow', 'co', 'co2'];
        
        for (let i = 0; i < 80; i++) {
            const location = locations[i % locations.length];
            const type = types[i % types.length];
            const seed = i * 12345;
            
            let x, y;
            switch(location) {
                case 'shaft':
                    x = 80 + seededRandom(seed) * 240;
                    y = 50 + (i % 20) * 20;
                    break;
                case 'hearth':
                    x = 100 + seededRandom(seed + 100) * 200;
                    y = 400 + (i % 10) * 15;
                    break;
                case 'tuyere':
                    x = 150 + (i % 8) * 25;
                    y = 350;
                    break;
                case 'taphole':
                    x = 180 + (i % 4) * 20;
                    y = 500 + (i % 4) * 10;
                    break;
            }
            
            positions.push({
                sensorId: i,
                location: location,
                type: type,
                x: x,
                y: y,
                sensorData: null
            });
        }
        return positions;
    }
    
    const SENSOR_POSITIONS = generateSensorPositions();
    
    function getSensorStatus(value, type) {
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
    
    function drawFurnaceCanvas(canvasId, furnaceId, furnaceData, onSensorClick) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        
        const gradient = ctx.createLinearGradient(0, 0, 0, 600);
        gradient.addColorStop(0, '#5a5a5a');
        gradient.addColorStop(1, '#3a3a3a');
        ctx.fillStyle = gradient;
        
        ctx.beginPath();
        ctx.moveTo(80, 30);
        ctx.lineTo(320, 30);
        ctx.lineTo(340, 80);
        ctx.lineTo(360, 180);
        ctx.lineTo(350, 280);
        ctx.lineTo(340, 380);
        ctx.lineTo(320, 480);
        ctx.lineTo(300, 550);
        ctx.lineTo(100, 550);
        ctx.lineTo(80, 480);
        ctx.lineTo(60, 380);
        ctx.lineTo(50, 280);
        ctx.lineTo(40, 180);
        ctx.lineTo(60, 80);
        ctx.closePath();
        ctx.fill();
        
        ctx.strokeStyle = '#888';
        ctx.lineWidth = 3;
        ctx.stroke();
        
        ctx.fillStyle = '#ff6b35';
        ctx.fillRect(140, 350, 120, 30);
        
        ctx.fillStyle = '#8b4513';
        ctx.fillRect(170, 500, 60, 25);
        
        ctx.font = '12px Microsoft YaHei';
        ctx.fillStyle = '#fff';
        ctx.fillText('炉身', 180, 100);
        ctx.fillText('炉缸', 180, 420);
        ctx.fillText('风口', 185, 345);
        ctx.fillText('出铁口', 175, 495);
        
        if (!furnaceData || !furnaceData.sensors) return;
        
        const sensors = furnaceData.sensors;
        
        SENSOR_POSITIONS.forEach((pos, idx) => {
            const sensor = sensors.find(s => s.sensor_id === `${furnaceId}_S${String(idx).padStart(3, '0')}`);
            if (!sensor) return;
            
            const status = getSensorStatus(sensor.value, sensor.type);
            const color = getStatusColor(status);
            
            ctx.beginPath();
            ctx.arc(pos.x, pos.y, 8, 0, Math.PI * 2);
            ctx.fillStyle = color;
            ctx.fill();
            ctx.strokeStyle = '#fff';
            ctx.lineWidth = 2;
            ctx.stroke();
            
            pos.sensorData = sensor;
        });
        
        if (onSensorClick) {
            canvas.onclick = (e) => {
                const rect = canvas.getBoundingClientRect();
                const scaleX = canvas.width / rect.width;
                const scaleY = canvas.height / rect.height;
                const x = (e.clientX - rect.left) * scaleX;
                const y = (e.clientY - rect.top) * scaleY;
                
                SENSOR_POSITIONS.forEach(pos => {
                    const dist = Math.sqrt((x - pos.x) ** 2 + (y - pos.y) ** 2);
                    if (dist < 15 && pos.sensorData) {
                        onSensorClick(pos.sensorData);
                    }
                });
            };
        }
    }
    
    function drawTrendChart(canvasId, history, type, predictions) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        
        if (!history || history.length < 2) {
            ctx.fillStyle = '#888';
            ctx.font = '14px Microsoft YaHei';
            ctx.fillText('暂无历史数据', 120, 100);
            return;
        }
        
        const values = history.map(h => h.value);
        let minVal = Math.min(...values) * 0.95;
        let maxVal = Math.max(...values) * 1.05;

        if (predictions && predictions.length > 0) {
            const predValues = predictions.map(p => p.predicted_value || p.value);
            minVal = Math.min(minVal, ...predValues) * 0.95;
            maxVal = Math.max(maxVal, ...predValues) * 1.05;
        }

        const range = maxVal - minVal || 1;
        
        const rangeNormal = NORMAL_RANGES[type];
        if (rangeNormal) {
            const y1 = 180 - ((rangeNormal.max - minVal) / range) * 160;
            const y2 = 180 - ((rangeNormal.min - minVal) / range) * 160;
            ctx.fillStyle = 'rgba(39, 174, 96, 0.2)';
            ctx.fillRect(30, Math.min(y1, y2), 310, Math.abs(y2 - y1));
        }
        
        ctx.strokeStyle = '#555';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(30, 10);
        ctx.lineTo(30, 180);
        ctx.lineTo(340, 180);
        ctx.stroke();
        
        ctx.strokeStyle = '#3498db';
        ctx.lineWidth = 2;
        ctx.beginPath();
        
        history.forEach((point, i) => {
            const x = 30 + (i / (history.length - 1)) * 310;
            const y = 180 - ((point.value - minVal) / range) * 160;
            
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        });
        ctx.stroke();

        if (predictions && predictions.length > 0) {
            const lastHistX = 30 + 310;
            const lastHistY = 180 - ((values[values.length - 1] - minVal) / range) * 160;

            ctx.strokeStyle = '#e74c3c';
            ctx.setLineDash([6, 4]);
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(lastHistX, lastHistY);

            const predStepX = 310 / (predictions.length);
            predictions.forEach((p, i) => {
                const predVal = p.predicted_value || p.value;
                const x = lastHistX + (i + 1) * predStepX * 0.3;
                const y = 180 - ((predVal - minVal) / range) * 160;
                ctx.lineTo(Math.min(x, 340), y);
            });
            ctx.stroke();
            ctx.setLineDash([]);

            predictions.forEach((p, i) => {
                const predVal = p.predicted_value || p.value;
                const deviation = p.deviation_pct || 0;
                if (deviation > 10) {
                    const x = lastHistX + (i + 1) * predStepX * 0.3;
                    const y = 180 - ((predVal - minVal) / range) * 160;
                    if (x <= 340) {
                        ctx.beginPath();
                        ctx.arc(Math.min(x, 340), y, 5, 0, Math.PI * 2);
                        ctx.fillStyle = deviation > 20 ? '#e74c3c' : '#f1c40f';
                        ctx.fill();
                        ctx.strokeStyle = '#fff';
                        ctx.lineWidth = 1;
                        ctx.stroke();

                        if (deviation > 20) {
                            ctx.fillStyle = '#e74c3c';
                            ctx.font = '9px Microsoft YaHei';
                            ctx.fillText('⚠', Math.min(x, 340) - 4, y - 8);
                        }
                    }
                }
            });
        }
        
        const range2 = NORMAL_RANGES[type];
        if (range2) {
            const avg = (range2.min + range2.max) / 2;
            history.forEach((point, i) => {
                const deviation = Math.abs(point.value - avg) / avg;
                if (deviation > 0.1) {
                    const x = 30 + (i / (history.length - 1)) * 310;
                    const y = 180 - ((point.value - minVal) / range) * 160;
                    
                    ctx.beginPath();
                    ctx.arc(x, y, 4, 0, Math.PI * 2);
                    ctx.fillStyle = deviation > 0.2 ? '#e74c3c' : '#f1c40f';
                    ctx.fill();
                }
            });
        }
        
        ctx.fillStyle = '#888';
        ctx.font = '10px Microsoft YaHei';
        ctx.fillText(maxVal.toFixed(1), 5, 15);
        ctx.fillText(minVal.toFixed(1), 5, 180);

        if (predictions && predictions.length > 0) {
            ctx.fillStyle = '#e74c3c';
            ctx.font = '10px Microsoft YaHei';
            ctx.fillText('--- 预测', 100, 195);
        }
    }
    
    function getLocationName(location) {
        return LOCATION_NAMES[location] || location;
    }
    
    function getTypeName(type) {
        return TYPE_NAMES[type] || type;
    }
    
    return {
        drawFurnaceCanvas,
        drawTrendChart,
        getSensorStatus,
        getStatusColor,
        getLocationName,
        getTypeName,
        getNormalRanges: () => NORMAL_RANGES,
        SENSOR_POSITIONS
    };
})();
