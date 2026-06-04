const BlowdownManager = (function() {
    const API_BASE = 'http://localhost:8000/api';
    let currentFurnace = null;

    const REASONS = {
        'planned_maintenance': '计划检修',
        'equipment_failure': '设备故障',
        'furnace_abnormal': '炉况异常',
        'raw_material_shortage': '原料短缺',
        'power_outage': '停电',
        'other': '其他'
    };

    async function loadBlowdownStatus(furnaceId) {
        if (!furnaceId) return;
        currentFurnace = furnaceId;

        try {
            const resp = await fetch(`${API_BASE}/furnace/${furnaceId}/blowdown/status`);
            const data = await resp.json();
            renderBlowdownStatus(data);
        } catch (e) {
            console.error('[BlowdownManager] Status load error:', e);
        }
    }

    async function startBlowdown(furnaceId, reason, notes) {
        try {
            const params = new URLSearchParams({ reason, notes });
            const resp = await fetch(
                `${API_BASE}/furnace/${furnaceId}/blowdown/start?${params}`,
                { method: 'POST' }
            );
            const data = await resp.json();
            if (data.status === 'success') {
                await loadBlowdownStatus(furnaceId);
            } else {
                alert(data.message || '操作失败');
            }
        } catch (e) {
            console.error('[BlowdownManager] Start error:', e);
            alert('休风操作失败');
        }
    }

    async function endBlowdown(furnaceId, notes) {
        try {
            const params = new URLSearchParams({ notes });
            const resp = await fetch(
                `${API_BASE}/furnace/${furnaceId}/blowdown/end?${params}`,
                { method: 'POST' }
            );
            const data = await resp.json();
            if (data.status === 'success' && data.blowon_plan) {
                renderBlowonPlan(data.blowon_plan, furnaceId);
            }
            await loadBlowdownStatus(furnaceId);
        } catch (e) {
            console.error('[BlowdownManager] End error:', e);
            alert('复风操作失败');
        }
    }

    async function markStepComplete(furnaceId, stepNumber) {
        try {
            const resp = await fetch(
                `${API_BASE}/furnace/${furnaceId}/blowdown/step-status?step_number=${stepNumber}&completed=true`,
                { method: 'POST' }
            );
            const data = await resp.json();
            const stepEl = document.querySelector(`.blowon-step[data-step="${stepNumber}"]`);
            if (stepEl) {
                stepEl.classList.add('completed');
                const checkEl = stepEl.querySelector('.step-check');
                if (checkEl) checkEl.textContent = '✅';
            }
        } catch (e) {
            console.error('[BlowdownManager] Step update error:', e);
        }
    }

    function renderBlowdownStatus(data) {
        const container = document.getElementById('blowdownStatus');
        if (!container) return;

        const active = data.active_blowdown;
        const history = data.history || [];

        let html = '';

        if (active) {
            const reasonName = REASONS[active.reason] || active.reason;
            const startTime = new Date(active.start_time).toLocaleString('zh-CN');
            html += `
                <div class="blowdown-active">
                    <div class="blowdown-active-header">🔴 休风中</div>
                    <div class="blowdown-info">
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">原因</span>
                            <span class="blowdown-value">${reasonName}</span>
                        </div>
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">开始时间</span>
                            <span class="blowdown-value">${startTime}</span>
                        </div>
                        ${active.current_temp_at_stop ? `
                        <div class="blowdown-info-item">
                            <span class="blowdown-label">停风温度</span>
                            <span class="blowdown-value">${active.current_temp_at_stop.toFixed(1)}℃</span>
                        </div>` : ''}
                    </div>
                    <div class="blowdown-actions">
                        <textarea id="blowdownEndNotes" class="blowdown-notes" placeholder="备注（可选）"></textarea>
                        <button class="btn btn-danger" onclick="BlowdownManager.handleEndBlowdown()">结束休风 → 生成复风计划</button>
                    </div>
                </div>
            `;
        } else {
            html += `
                <div class="blowdown-inactive">
                    <div class="blowdown-inactive-header">🟢 正常运行中</div>
                    <div class="blowdown-start-form">
                        <select id="blowdownReason" class="blowdown-select">
                            ${Object.entries(REASONS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}
                        </select>
                        <textarea id="blowdownStartNotes" class="blowdown-notes" placeholder="休风备注（可选）"></textarea>
                        <button class="btn btn-warning" onclick="BlowdownManager.handleStartBlowdown()">记录休风</button>
                    </div>
                </div>
            `;
        }

        if (history.length > 0) {
            html += `<div class="blowdown-history-title">历史记录</div>`;
            html += history.slice(0, 5).map(h => {
                const reasonName = REASONS[h.reason] || h.reason;
                const start = new Date(h.start_time).toLocaleString('zh-CN');
                const duration = h.duration_minutes ? `${h.duration_minutes}分钟` : '进行中';
                return `
                    <div class="blowdown-history-item">
                        <span class="bh-reason">${reasonName}</span>
                        <span class="bh-time">${start}</span>
                        <span class="bh-duration">${duration}</span>
                    </div>
                `;
            }).join('');
        }

        container.innerHTML = html;
    }

    function renderBlowonPlan(plan, furnaceId) {
        const container = document.getElementById('blowonPlanContainer');
        if (!container) return;

        const severityLabels = {
            'short': '短时休风（≤30分钟）',
            'medium': '中等休风（30分钟~2小时）',
            'long': '长时休风（2~8小时）',
            'extended': '超长休风（>8小时）'
        };

        let html = `
            <div class="blowon-plan">
                <div class="blowon-plan-header">📋 复风操作计划</div>
                <div class="blowon-summary">
                    <div class="blowon-stat">
                        <span class="blowon-label">休风级别</span>
                        <span class="blowon-value">${severityLabels[plan.severity] || plan.severity}</span>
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
                        <span class="blowon-label">恢复风量速率</span>
                        <span class="blowon-value">${plan.wind_recovery_rate}/次</span>
                    </div>
                    <div class="blowon-stat">
                        <span class="blowon-label">预计恢复时间</span>
                        <span class="blowon-value">~${plan.estimated_total_minutes}分钟</span>
                    </div>
                </div>
                ${plan.temp_adjustment ? `<div class="blowon-temp-adj">⚠️ ${plan.temp_adjustment}</div>` : ''}
                <div class="blowon-steps">
                    <div class="blowon-steps-title">操作步骤</div>
                    ${plan.steps.map(step => `
                        <div class="blowon-step" data-step="${step.step_number}">
                            <div class="step-header">
                                <span class="step-number">${step.step_number}</span>
                                <span class="step-title">${step.title}</span>
                                <span class="step-check">⬜</span>
                            </div>
                            <div class="step-desc">${step.description}</div>
                            <div class="step-action">操作: ${step.action}</div>
                            <div class="step-meta">
                                <span>预计${step.duration_minutes}分钟</span>
                                <button class="btn btn-sm btn-success"
                                    onclick="BlowdownManager.handleMarkStep(${step.step_number})">
                                    完成此步
                                </button>
                            </div>
                        </div>
                    `).join('')}
                </div>
                <div class="blowon-safety">
                    <div class="safety-title">🛡️ 安全提醒</div>
                    <ul>
                        ${plan.safety_reminders.map(r => `<li>${r}</li>`).join('')}
                    </ul>
                </div>
            </div>
        `;

        container.innerHTML = html;
        container.style.display = 'block';
    }

    function handleStartBlowdown() {
        if (!currentFurnace) return;
        const reason = document.getElementById('blowdownReason')?.value || 'planned_maintenance';
        const notes = document.getElementById('blowdownStartNotes')?.value || '';
        startBlowdown(currentFurnace, reason, notes);
    }

    function handleEndBlowdown() {
        if (!currentFurnace) return;
        const notes = document.getElementById('blowdownEndNotes')?.value || '';
        endBlowdown(currentFurnace, notes);
    }

    function handleMarkStep(stepNumber) {
        if (!currentFurnace) return;
        markStepComplete(currentFurnace, stepNumber);
    }

    function setFurnace(furnaceId) {
        currentFurnace = furnaceId;
        loadBlowdownStatus(furnaceId);
        const planContainer = document.getElementById('blowonPlanContainer');
        if (planContainer) planContainer.style.display = 'none';
    }

    return {
        loadBlowdownStatus, setFurnace,
        handleStartBlowdown, handleEndBlowdown, handleMarkStep
    };
})();
