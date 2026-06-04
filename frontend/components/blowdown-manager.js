const BlowdownManagerComponent = (function() {
    const REASONS = {
        'planned_maintenance': '计划检修',
        'equipment_failure': '设备故障',
        'furnace_abnormal': '炉况异常',
        'raw_material_shortage': '原料短缺',
        'power_outage': '停电',
        'other': '其他'
    };

    const SEVERITY_LABELS = {
        'short': '短时休风（≤30分钟）',
        'medium': '中等休风（30分钟~2小时）',
        'long': '长时休风（2~8小时）',
        'extended': '超长休风（>8小时）'
    };

    let config = {
        apiBase: 'http://localhost:8000/api',
        statusContainerId: 'blowdownStatus',
        planContainerId: 'blowonPlanContainer',
        historyContainerId: 'blowdownHistory',
        resultFormId: 'blowonResultForm'
    };

    let currentFurnace = null;
    let currentStatus = null;
    let currentPlan = null;
    let durationTimer = null;

    function init(options = {}) {
        config = Object.assign({}, config, options);
        console.log('[BlowdownManagerComponent] Initialized');
    }

    function setFurnace(furnaceId) {
        currentFurnace = furnaceId;
        loadStatus();
        const planContainer = document.getElementById(config.planContainerId);
        if (planContainer) planContainer.style.display = 'none';
    }

    async function loadStatus() {
        if (!currentFurnace) {
            console.warn('[BlowdownManagerComponent] No furnace selected');
            return;
        }

        try {
            const resp = await fetch(
                `${config.apiBase}/furnace/${currentFurnace}/blowdown/status`
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();
            currentStatus = data;
            renderStatus(data);
            return data;
        } catch (e) {
            console.error('[BlowdownManagerComponent] Failed to load status:', e);
            showError('加载休风状态失败：' + e.message);
            throw e;
        }
    }

    async function startBlowdown(reason, notes = '') {
        if (!currentFurnace) {
            throw new Error('请先选择高炉');
        }
        if (!reason) {
            throw new Error('请选择休风原因');
        }

        try {
            const params = new URLSearchParams({ reason, notes });
            const resp = await fetch(
                `${config.apiBase}/furnace/${currentFurnace}/blowdown/start?${params}`,
                { method: 'POST' }
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();
            if (data.status === 'success') {
                await loadStatus();
                return data;
            } else {
                throw new Error(data.message || '休风操作失败');
            }
        } catch (e) {
            console.error('[BlowdownManagerComponent] Start blowdown error:', e);
            showError('休风操作失败：' + e.message);
            throw e;
        }
    }

    async function endBlowdown(notes = '') {
        if (!currentFurnace) {
            throw new Error('请先选择高炉');
        }

        try {
            const params = new URLSearchParams({ notes });
            const resp = await fetch(
                `${config.apiBase}/furnace/${currentFurnace}/blowdown/end?${params}`,
                { method: 'POST' }
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();
            if (data.status === 'success' && data.blowon_plan) {
                currentPlan = data.blowon_plan;
                renderBlowonPlan(data.blowon_plan);
            }
            await loadStatus();
            return data;
        } catch (e) {
            console.error('[BlowdownManagerComponent] End blowdown error:', e);
            showError('复风操作失败：' + e.message);
            throw e;
        }
    }

    async function updateStepStatus(stepNumber, completed = true) {
        if (!currentFurnace) {
            throw new Error('请先选择高炉');
        }
        if (stepNumber == null) {
            throw new Error('请指定步骤编号');
        }

        try {
            const params = new URLSearchParams({
                step_number: stepNumber,
                completed: completed
            });
            const resp = await fetch(
                `${config.apiBase}/furnace/${currentFurnace}/blowdown/step-status?${params}`,
                { method: 'POST' }
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();

            const stepEl = document.querySelector(
                `.blowon-step[data-step="${stepNumber}"]`
            );
            if (stepEl) {
                if (completed) {
                    stepEl.classList.add('completed');
                    const checkEl = stepEl.querySelector('.step-check');
                    if (checkEl) checkEl.textContent = '✅';
                } else {
                    stepEl.classList.remove('completed');
                    const checkEl = stepEl.querySelector('.step-check');
                    if (checkEl) checkEl.textContent = '⬜';
                }
            }

            updateProgressBar();
            return data;
        } catch (e) {
            console.error('[BlowdownManagerComponent] Update step status error:', e);
            showError('更新步骤状态失败：' + e.message);
            throw e;
        }
    }

    async function recordBlowonResult(result) {
        if (!currentFurnace) {
            throw new Error('请先选择高炉');
        }
        if (!result) {
            throw new Error('请提供复风结果数据');
        }

        try {
            const resp = await fetch(
                `${config.apiBase}/furnace/${currentFurnace}/blowon/result`,
                {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify(result)
                }
            );
            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}: ${resp.statusText}`);
            }
            const data = await resp.json();
            if (data.status === 'success') {
                showSuccess('复风效果记录已保存');
                await loadStatus();
            } else {
                throw new Error(data.message || '记录复风效果失败');
            }
            return data;
        } catch (e) {
            console.error('[BlowdownManagerComponent] Record blowon result error:', e);
            showError('记录复风效果失败：' + e.message);
            throw e;
        }
    }

    function renderStatus(data) {
        const container = document.getElementById(config.statusContainerId);
        if (!container) {
            console.warn('[BlowdownManagerComponent] Status container not found');
            return;
        }

        const active = data.active_blowdown;
        const history = data.history || [];

        stopDurationTimer();

        let html = '';

        if (active) {
            const reasonName = REASONS[active.reason] || active.reason;
            const startTime = new Date(active.start_time).toLocaleString('zh-CN');
            html += `
                <div class="blowdown-active">
                    <div class="blowdown-active-header">🔴 休风中</div>
                    <div class="blowdown-info">
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">状态</span>
                            <span class="blowdown-value">休风进行中</span>
                        </div>
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">原因</span>
                            <span class="blowdown-value">${reasonName}</span>
                        </div>
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">开始时间</span>
                            <span class="blowdown-value">${startTime}</span>
                        </div>
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">持续时长</span>
                            <span class="blowdown-value" id="blowdownDuration">计算中...</span>
                        </div>
                        ${active.current_temp_at_stop ? `
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">停风温度</span>
                            <span class="blowdown-value">${active.current_temp_at_stop.toFixed(1)}℃</span>
                        </div>` : ''}
                        ${active.notes ? `
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">备注</span>
                            <span class="blowdown-value">${escapeHtml(active.notes)}</span>
                        </div>` : ''}
                    </div>
                    <div class="blowdown-actions">
                        <textarea id="blowdownEndNotes" class="blowdown-notes" placeholder="复风备注（可选）"></textarea>
                        <button class="btn btn-danger" onclick="BlowdownManagerComponent.handleEndBlowdown()">
                            结束休风 → 生成复风计划
                        </button>
                    </div>
                </div>
            `;
        } else {
            html += `
                <div class="blowdown-inactive">
                    <div class="blowdown-inactive-header">🟢 正常运行中</div>
                    <div class="blowdown-start-form">
                        <label class="blowdown-label">休风原因</label>
                        <select id="blowdownReason" class="blowdown-select">
                            ${Object.entries(REASONS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}
                        </select>
                        <label class="blowdown-label">备注</label>
                        <textarea id="blowdownStartNotes" class="blowdown-notes" placeholder="休风备注（可选）"></textarea>
                        <button class="btn btn-warning" onclick="BlowdownManagerComponent.handleStartBlowdown()">
                            记录休风
                        </button>
                    </div>
                </div>
            `;
        }

        container.innerHTML = html;

        if (active) {
            startDurationTimer(active.start_time);
        }

        renderHistory(history);
    }

    function renderBlowonPlan(plan) {
        const container = document.getElementById(config.planContainerId);
        if (!container) {
            console.warn('[BlowdownManagerComponent] Plan container not found');
            return;
        }

        currentPlan = plan;
        const completedSteps = plan.steps.filter(s => s.completed).length;
        const totalSteps = plan.steps.length;
        const progress = totalSteps > 0 ? Math.round((completedSteps / totalSteps) * 100) : 0;

        let html = `
            <div class="blowon-plan">
                <div class="blowon-plan-header">📋 复风操作计划</div>
                
                <div class="blowon-progress-section">
                    <div class="blowon-progress-header">
                        <span>完成进度</span>
                        <span class="blowon-progress-text" id="blowonProgressText">${completedSteps}/${totalSteps} (${progress}%)</span>
                    </div>
                    <div class="blowon-progress-bar-bg">
                        <div class="blowon-progress-bar" id="blowonProgressBar" style="width: ${progress}%"></div>
                    </div>
                </div>

                <div class="blowon-summary">
                    <div class="blowon-stat">
                        <span class="blowon-label">休风级别</span>
                        <span class="blowon-value">${SEVERITY_LABELS[plan.severity] || plan.severity}</span>
                    </div>
                    <div class="blowon-stat">
                        <span class="blowon-label">休风时长</span>
                        <span class="blowon-value">${plan.blowdown_duration_minutes}分钟</span>
                    </div>
                    <div class="blowon-stat">
                        <span class="blowon-label">加焦量</span>
                        <span class="blowon-value">${plan.coke_addition_pct}% (~${plan.coke_addition_tons}吨)</span>
                    </div>
                    <div class="blowon-stat">
                        <span class="blowon-label">风量恢复速率</span>
                        <span class="blowon-value">${plan.wind_recovery_rate}/次</span>
                    </div>
                    <div class="blowon-stat">
                        <span class="blowon-label">预计总时间</span>
                        <span class="blowon-value">~${plan.estimated_total_minutes}分钟</span>
                    </div>
                </div>

                ${plan.adaptive_info ? `
                <div class="blowon-adaptive-info">
                    <div class="adaptive-title">📊 自适应调整</div>
                    <div class="adaptive-item">
                        <span class="adaptive-label">历史数据利用率</span>
                        <span class="adaptive-value">${plan.adaptive_info.history_utilization || 0}%</span>
                    </div>
                    ${plan.adaptive_info.adjustment_notes ? `
                    <div class="adaptive-item">
                        <span class="adaptive-label">调整说明</span>
                        <span class="adaptive-value">${escapeHtml(plan.adaptive_info.adjustment_notes)}</span>
                    </div>` : ''}
                    ${plan.adaptive_info.similar_cases ? `
                    <div class="adaptive-item">
                        <span class="adaptive-label">参考相似案例</span>
                        <span class="adaptive-value">${plan.adaptive_info.similar_cases}个</span>
                    </div>` : ''}
                </div>` : ''}

                ${plan.temp_adjustment ? `
                <div class="blowon-temp-adj">⚠️ ${escapeHtml(plan.temp_adjustment)}</div>
                ` : ''}

                <div class="blowon-timeline">
                    <div class="blowon-steps-title">操作步骤时间轴</div>
                    <div class="timeline-container">
                        ${plan.steps.map((step, index) => `
                            <div class="timeline-item ${step.completed ? 'completed' : ''}" data-step="${step.step_number}">
                                <div class="timeline-dot"></div>
                                ${index < plan.steps.length - 1 ? '<div class="timeline-line"></div>' : ''}
                            </div>
                        `).join('')}
                    </div>
                </div>

                <div class="blowon-steps">
                    <div class="blowon-steps-title">操作步骤详情</div>
                    ${plan.steps.map(step => `
                        <div class="blowon-step ${step.completed ? 'completed' : ''}" data-step="${step.step_number}">
                            <div class="step-header">
                                <span class="step-number">${step.step_number}</span>
                                <span class="step-title">${escapeHtml(step.title)}</span>
                                <span class="step-check">${step.completed ? '✅' : '⬜'}</span>
                            </div>
                            <div class="step-desc">${escapeHtml(step.description)}</div>
                            <div class="step-action">操作: ${escapeHtml(step.action)}</div>
                            ${step.parameters ? `
                            <div class="step-params">
                                ${Object.entries(step.parameters).map(([k, v]) => 
                                    `<span class="param-item"><strong>${k}:</strong> ${v}</span>`
                                ).join('')}
                            </div>` : ''}
                            <div class="step-meta">
                                <span>预计${step.duration_minutes}分钟</span>
                                <button class="btn btn-sm ${step.completed ? 'btn-secondary' : 'btn-success'}"
                                    onclick="BlowdownManagerComponent.handleMarkStep(${step.step_number}, ${!step.completed})">
                                    ${step.completed ? '取消完成' : '完成此步'}
                                </button>
                            </div>
                        </div>
                    `).join('')}
                </div>

                <div class="blowon-safety">
                    <div class="safety-title">🛡️ 安全提醒</div>
                    <ul>
                        ${plan.safety_reminders.map(r => `<li>${escapeHtml(r)}</li>`).join('')}
                    </ul>
                </div>

                <div class="blowon-result-form-section">
                    <div class="result-form-title">📝 复风效果记录</div>
                    <form id="${config.resultFormId}" class="blowon-result-form" onsubmit="BlowdownManagerComponent.handleSubmitResult(event)">
                        <div class="form-row">
                            <div class="form-group">
                                <label>实际复风时间（分钟）</label>
                                <input type="number" name="actual_duration_minutes" required 
                                    placeholder="输入实际用时" min="1">
                            </div>
                            <div class="form-group">
                                <label>加焦效果评分</label>
                                <select name="coke_effect_rating" required>
                                    <option value="">请选择</option>
                                    <option value="excellent">优秀</option>
                                    <option value="good">良好</option>
                                    <option value="normal">一般</option>
                                    <option value="poor">较差</option>
                                </select>
                            </div>
                        </div>
                        <div class="form-row">
                            <div class="form-group">
                                <label>风量恢复速率评价</label>
                                <select name="wind_recovery_rating" required>
                                    <option value="">请选择</option>
                                    <option value="excellent">优秀</option>
                                    <option value="good">良好</option>
                                    <option value="normal">一般</option>
                                    <option value="poor">较差</option>
                                </select>
                            </div>
                            <div class="form-group">
                                <label>炉温恢复效果评分</label>
                                <select name="temp_recovery_rating" required>
                                    <option value="">请选择</option>
                                    <option value="excellent">优秀</option>
                                    <option value="good">良好</option>
                                    <option value="normal">一般</option>
                                    <option value="poor">较差</option>
                                </select>
                            </div>
                        </div>
                        <div class="form-group">
                            <label>总体评价</label>
                            <textarea name="overall_notes" class="blowdown-notes" 
                                placeholder="请输入本次复风的总体评价和经验总结..."></textarea>
                        </div>
                        <div class="form-group">
                            <label>遇到的问题</label>
                            <textarea name="issues_encountered" class="blowdown-notes" 
                                placeholder="请输入复风过程中遇到的问题..."></textarea>
                        </div>
                        <div class="form-actions">
                            <button type="submit" class="btn btn-primary">保存复风效果记录</button>
                        </div>
                    </form>
                </div>
            </div>
        `;

        container.innerHTML = html;
        container.style.display = 'block';
    }

    function renderHistory(history) {
        const container = document.getElementById(config.historyContainerId);
        if (!container) {
            console.warn('[BlowdownManagerComponent] History container not found');
            return;
        }

        if (history.length === 0) {
            container.innerHTML = `
                <div class="blowdown-history-title">历史记录</div>
                <div class="empty-history">暂无历史记录</div>
            `;
            return;
        }

        let html = `<div class="blowdown-history-title">历史记录</div>`;
        html += `<div class="blowdown-history-list">`;
        html += history.slice(0, 10).map(h => {
            const reasonName = REASONS[h.reason] || h.reason;
            const start = new Date(h.start_time).toLocaleString('zh-CN');
            const end = h.end_time ? new Date(h.end_time).toLocaleString('zh-CN') : '进行中';
            const duration = h.duration_minutes ? `${h.duration_minutes}分钟` : '进行中';
            return `
                <div class="blowdown-history-item-detail">
                    <div class="history-header">
                        <span class="history-reason">${reasonName}</span>
                        <span class="history-duration">${duration}</span>
                    </div>
                    <div class="history-times">
                        <span>开始: ${start}</span>
                        ${h.end_time ? `<span>结束: ${end}</span>` : ''}
                    </div>
                    ${h.blowon_result ? `
                    <div class="history-result">
                        <span>效果评分: ${getRatingLabel(h.blowon_result.overall_rating)}</span>
                        ${h.blowon_result.actual_duration_minutes ? 
                            `<span>实际用时: ${h.blowon_result.actual_duration_minutes}分钟</span>` : ''}
                    </div>` : ''}
                    ${h.notes ? `<div class="history-notes">备注: ${escapeHtml(h.notes)}</div>` : ''}
                </div>
            `;
        }).join('');
        html += `</div>`;

        container.innerHTML = html;
    }

    function destroy() {
        stopDurationTimer();
        currentFurnace = null;
        currentStatus = null;
        currentPlan = null;
        console.log('[BlowdownManagerComponent] Destroyed');
    }

    function handleStartBlowdown() {
        const reason = document.getElementById('blowdownReason')?.value || 'planned_maintenance';
        const notes = document.getElementById('blowdownStartNotes')?.value || '';
        startBlowdown(reason, notes);
    }

    function handleEndBlowdown() {
        const notes = document.getElementById('blowdownEndNotes')?.value || '';
        endBlowdown(notes);
    }

    function handleMarkStep(stepNumber, completed = true) {
        updateStepStatus(stepNumber, completed);
    }

    function handleSubmitResult(event) {
        event.preventDefault();
        const form = document.getElementById(config.resultFormId);
        if (!form) return;

        const formData = new FormData(form);
        const result = {
            actual_duration_minutes: parseInt(formData.get('actual_duration_minutes')),
            coke_effect_rating: formData.get('coke_effect_rating'),
            wind_recovery_rating: formData.get('wind_recovery_rating'),
            temp_recovery_rating: formData.get('temp_recovery_rating'),
            overall_notes: formData.get('overall_notes') || '',
            issues_encountered: formData.get('issues_encountered') || ''
        };

        const ratings = ['excellent', 'good', 'normal', 'poor'];
        const ratingValues = { excellent: 4, good: 3, normal: 2, poor: 1 };
        let total = 0;
        let count = 0;
        ['coke_effect_rating', 'wind_recovery_rating', 'temp_recovery_rating'].forEach(key => {
            if (ratings.includes(result[key])) {
                total += ratingValues[result[key]];
                count++;
            }
        });
        if (count > 0) {
            const avg = total / count;
            if (avg >= 3.5) result.overall_rating = 'excellent';
            else if (avg >= 2.5) result.overall_rating = 'good';
            else if (avg >= 1.5) result.overall_rating = 'normal';
            else result.overall_rating = 'poor';
        }

        recordBlowonResult(result);
    }

    function startDurationTimer(startTime) {
        const updateDuration = () => {
            const el = document.getElementById('blowdownDuration');
            if (!el) {
                stopDurationTimer();
                return;
            }
            const start = new Date(startTime).getTime();
            const now = Date.now();
            const diff = Math.floor((now - start) / 1000);
            const hours = Math.floor(diff / 3600);
            const minutes = Math.floor((diff % 3600) / 60);
            const seconds = diff % 60;
            if (hours > 0) {
                el.textContent = `${hours}小时${minutes}分钟${seconds}秒`;
            } else if (minutes > 0) {
                el.textContent = `${minutes}分钟${seconds}秒`;
            } else {
                el.textContent = `${seconds}秒`;
            }
        };
        updateDuration();
        durationTimer = setInterval(updateDuration, 1000);
    }

    function stopDurationTimer() {
        if (durationTimer) {
            clearInterval(durationTimer);
            durationTimer = null;
        }
    }

    function updateProgressBar() {
        if (!currentPlan || !currentPlan.steps) return;

        const completedSteps = currentPlan.steps.filter(s => s.completed).length;
        const totalSteps = currentPlan.steps.length;
        const progress = totalSteps > 0 ? Math.round((completedSteps / totalSteps) * 100) : 0;

        const progressBar = document.getElementById('blowonProgressBar');
        const progressText = document.getElementById('blowonProgressText');

        if (progressBar) progressBar.style.width = `${progress}%`;
        if (progressText) progressText.textContent = `${completedSteps}/${totalSteps} (${progress}%)`;
    }

    function showError(message) {
        alert('❌ ' + message);
    }

    function showSuccess(message) {
        alert('✅ ' + message);
    }

    function escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    function getRatingLabel(rating) {
        const labels = {
            'excellent': '优秀',
            'good': '良好',
            'normal': '一般',
            'poor': '较差'
        };
        return labels[rating] || rating || '--';
    }

    window.BlowdownManagerComponent = {
        init,
        setFurnace,
        loadStatus,
        startBlowdown,
        endBlowdown,
        updateStepStatus,
        recordBlowonResult,
        renderStatus,
        renderBlowonPlan,
        destroy,
        handleStartBlowdown,
        handleEndBlowdown,
        handleMarkStep,
        handleSubmitResult
    };

    return window.BlowdownManagerComponent;
})();
