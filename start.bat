@echo off
echo ========================================
echo 钢铁厂高炉炉况诊断与预警系统
echo ========================================
echo.

echo [1/4] 检查Python环境...
python --version
if errorlevel 1 (
    echo 错误: 未找到Python，请先安装Python 3.8+
    pause
    exit /b 1
)

echo.
echo [2/4] 安装依赖包...
pip install -r requirements.txt

echo.
echo [3/4] 配置说明:
echo 请修改 config/settings.py 中的配置:
echo - INFLUXDB_TOKEN: 你的InfluxDB token
echo - INFLUXDB_ORG: 你的组织名称
echo - WECHAT_WEBHOOK_URL: 企业微信机器人webhook (可选)
echo.

echo [4/4] 启动服务:
echo 请按以下顺序启动:
echo 1. 启动InfluxDB服务
echo 2. 运行: python scripts/init_influxdb.py (首次运行)
echo 3. 运行: cd backend ^&^& python main.py (启动后端API)
echo 4. 运行: python scripts/modbus_simulator.py (启动模拟器, 新终端)
echo 5. 在浏览器打开: frontend/index.html
echo.

echo 按任意键退出...
pause >nul
