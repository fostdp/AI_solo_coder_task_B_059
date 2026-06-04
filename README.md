# 钢铁厂高炉炉况诊断与预警系统

## 项目概述

本系统实现了钢铁厂4座高炉的实时监控、炉况诊断与预警功能。每座高炉布设80个传感器，通过Modbus TCP协议每10秒上报温度、压力、流量、煤气成分等数据，后端进行数据清洗、诊断评分和分级告警。

## 系统架构

```
                              ┌─────────────────────────────────────────────────┐
                              │                 Docker Network                   │
                              │                                                  │
  ┌──────────────┐            │  ┌──────────────┐    Redis Pub/Sub               │
  │   Browser    │◄──────────┼──│    Nginx     │    ┌───────────────┐           │
  │  (Canvas)    │  :80      │  │  Gzip/Cache  │    │     Redis     │           │
  └──────────────┘            │  └──────┬───────┘    │   :6379       │           │
                              │         │            └──┬───┬───┬───┘           │
                              │         ▼               │   │   │               │
                              │  ┌──────────────┐        │   │   │               │
                              │  │   FastAPI    │        │   │   │               │
                              │  │  gunicorn    │        │   │   │               │
                              │  │  :8000       │        │   │   │               │
                              │  └──┬───┬───┬───┘        │   │   │               │
                              │     │   │   │            │   │   │               │
                              │     ▼   ▼   ▼            ▼   ▼   ▼               │
                              │  ┌─────────────────────────────────────┐        │
                              │  │ ModbusGate │ DataPipe │ Diagnoser │ Alarm  │        │
                              │  │  raw_data  │ cleaned  │ diagnosis  │ event  │        │
                              │  └──────┬──────┴──────────┴────────────┘        │
                              │         │                                        │
                              │         ▼                                        │
                              │  ┌──────────────┐    ┌──────────────┐           │
                              │  │  InfluxDB    │    │Modbus Sim    │           │
                              │  │   :8086      │    │  :502-505    │           │
                              │  └──────────────┘    └──────────────┘           │
                              │                                                  │
                              └─────────────────────────────────────────────────┘
```

### 数据流

```
Modbus模拟器 ──TCP/502-505──▶ ModbusGateway ──Redis Pub──▶ DataPipeline
                                                               │
                                                          InfluxDB写入
                                                               │
                                                    ──Redis Pub──▶ FurnaceDiagnoser
                                                                       │
                                                              ──Redis Pub──▶ AlarmDispatcher
                                                                               │
                                                                      Redis Queue ──▶ 企业微信
```

### 模块通信（Redis Pub/Sub 通道）

| 通道名 | Redis Key | 发布者 | 订阅者 |
|--------|-----------|--------|--------|
| 原始传感器数据 | `bf:raw:sensor_data` | ModbusGateway | DataPipeline |
| 清洗后传感器数据 | `bf:cleaned:sensor_data` | DataPipeline | FurnaceDiagnoser, AlarmDispatcher |
| 诊断结果 | `bf:diagnosis:result` | FurnaceDiagnoser | AlarmDispatcher |
| 告警事件 | `bf:alarm:event` | AlarmDispatcher | 外部订阅者 |

## 目录结构

```
blast-furnace-system/
├── docker-compose.yml           # Docker编排
├── requirements.txt             # Python依赖
├── config/
│   ├── settings.py             # 系统配置
│   ├── diagnosis_weights.yaml  # 诊断权重配置（每座高炉可定制）
│   └── simulator_config.yaml   # 模拟器参数配置
├── docker/
│   ├── backend/Dockerfile      # FastAPI多阶段构建
│   ├── influxdb/Dockerfile     # InfluxDB + 初始化脚本
│   │   └── init-influxdb.sh    # 保留策略+降采样任务
│   ├── modbus-simulator/Dockerfile  # 模拟器镜像
│   └── nginx/
│       ├── Dockerfile          # Nginx镜像
│       ├── nginx.conf          # 主配置（Gzip/缓存）
│       └── conf.d/default.conf  # 反向代理+静态资源
├── backend/
│   ├── main.py                 # FastAPI协调层（API + 生命周期管理）
│   └── modules/
│       ├── __init__.py         # 延迟导入
│       ├── constants.py        # 共享常量
│       ├── weight_config.py    # YAML权重加载器
│       ├── modbus_gateway.py   # Modbus连接管理+数据采集
│       ├── data_pipeline.py    # 数据清洗+InfluxDB写入
│       ├── furnace_diagnoser.py # 四维度诊断评分
│       └── alarm_dispatcher.py  # 告警评估+消息队列推送
├── frontend/
│   ├── index.html
│   ├── css/style.css
│   └── js/
│       ├── furnace_profile.js  # 高炉剖面图Canvas绘制
│       ├── thumbnail_manager.js # 缩略图单Canvas管理
│       └── app.js              # 主控制器
└── scripts/
    ├── init_influxdb.py        # InfluxDB初始化
    └── modbus_simulator.py     # 可配置Modbus模拟器
```

## 快速部署（Docker Compose）

### 前置要求

- Docker 20.10+
- Docker Compose V2+
- 至少 4GB 可用内存

### 一键启动

```bash
# 克隆项目
cd blast-furnace-system

# 配置企业微信 Webhook（可选）
export WECHAT_WEBHOOK_URL="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-key"

# 构建并启动所有服务
docker compose up -d --build

# 查看服务状态
docker compose ps

# 查看日志
docker compose logs -f backend
```

### 访问地址

| 服务 | 地址 | 说明 |
|------|------|------|
| 前端界面 | http://localhost | Nginx静态资源 + 反向代理 |
| 后端API | http://localhost/api/ | 通过Nginx代理 |
| 后端直连 | http://localhost:8000 | FastAPI直连（调试用） |
| InfluxDB | http://localhost:8086 | 管理界面 admin/SteelPlant2024! |
| Redis | localhost:6379 | Redis数据 |

### 停止服务

```bash
docker compose down

# 停止并清除数据卷
docker compose down -v
```

## 手动部署（非Docker）

### 1. 环境要求

- Python 3.8+
- Redis 6.0+
- InfluxDB 2.0+
- Nginx（可选，用于生产环境）

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 启动基础服务

```bash
# 启动 Redis
redis-server

# 启动 InfluxDB
influxd
```

### 4. 初始化 InfluxDB

```bash
python scripts/init_influxdb.py
```

### 5. 启动后端服务

```bash
# 开发模式
cd backend && python main.py

# 生产模式（gunicorn + uvicorn worker）
cd backend
gunicorn main:app \
    --workers 4 \
    --worker-class uvicorn.workers.UvicornWorker \
    --bind 0.0.0.0:8000 \
    --timeout 120
```

### 6. 启动 Modbus 模拟器

```bash
python scripts/modbus_simulator.py
```

## 模拟器配置说明

模拟器通过 YAML 配置文件 `config/simulator_config.yaml` 控制所有参数，也支持环境变量覆盖。

### 核心参数

| 参数 | YAML路径 | 环境变量 | 默认值 | 说明 |
|------|---------|---------|--------|------|
| 高炉数量 | `furnace_count` | `FURNACE_COUNT` | 4 | 模拟的高炉数量 |
| 每座传感器数 | `sensors_per_furnace` | `SENSORS_PER_FURNACE` | 80 | 每座高炉传感器数 |
| 采集间隔 | `poll_interval_seconds` | `POLL_INTERVAL` | 10 | 数据上报间隔(秒) |
| 起始端口 | `base_port` | `BASE_PORT` | 502 | Modbus TCP起始端口 |

### 每座高炉独立配置

```yaml
furnaces:
  BF1:
    port_offset: 0                    # 端口偏移（base_port + offset）
    abnormal_probability: 0.10        # 异常触发概率（0-1）
    abnormal_duration_cycles: 12      # 异常持续周期数（每周期=poll_interval秒）
  BF2:
    port_offset: 1
    abnormal_probability: 0.15        # BF2更频繁异常
    abnormal_duration_cycles: 18      # 异常持续更久
```

### 正常参数范围

每种传感器类型 × 每个位置可独立配置基准值和波动百分比：

```yaml
normal_ranges:
  temperature:
    shaft:   { base: 1200, variation_pct: 5 }    # 1200 ± 5% = 1140~1260
    hearth:  { base: 1500, variation_pct: 5 }
    tuyere:  { base: 2000, variation_pct: 5 }
    taphole: { base: 1450, variation_pct: 5 }
  pressure:
    shaft:   { base: 180, variation_pct: 5 }
    # ... 其余类似
```

### 异常参数覆盖

当模拟器进入异常状态时，指定传感器类型×位置的值会乘以一个系数范围：

```yaml
abnormal_overrides:
  temperature:
    tuyere:  { multiplier: [1.15, 1.25] }   # 风口温度升高15%~25%
    shaft:   { multiplier: [0.85, 0.95] }    # 炉身温度下降5%~15%
  pressure:
    hearth:  { multiplier: [1.10, 1.20] }   # 炉缸压力升高10%~20%
  flow:
    hearth:  { multiplier: [0.80, 0.90] }    # 炉缸流量下降10%~20%
```

### 运行时环境变量

在 Docker 环境中，也可通过环境变量覆盖关键参数：

```bash
docker compose run -e FURNACE_COUNT=2 -e POLL_INTERVAL=5 modbus-simulator
```

## 诊断权重配置

诊断引擎权重通过 `config/diagnosis_weights.yaml` 配置，支持每座高炉不同权重：

```yaml
default:                           # 默认权重
  tuyere_temp_distribution: 0.30
  shaft_pressure_gradient:  0.25
  gas_utilization:          0.25
  hot_metal_temp:           0.20

BF2:                               # 2号高炉：风口温度更重要
  tuyere_temp_distribution: 0.35
  shaft_pressure_gradient:  0.25
  gas_utilization:          0.20
  hot_metal_temp:           0.20

BF4:                               # 4号高炉：煤气利用率更重要
  tuyere_temp_distribution: 0.30
  shaft_pressure_gradient:  0.25
  gas_utilization:          0.30
  hot_metal_temp:           0.15
```

运行时热重载权重（无需重启）：

```bash
curl -X POST http://localhost:8000/api/system/reload-weights
```

## InfluxDB 数据保留与降采样

| Bucket | 粒度 | 保留期 | 用途 |
|--------|------|--------|------|
| `blast-furnace` | 原始（10s） | 30天 | 实时监控 |
| `blast-furnace-5m` | 5分钟均值 | 7天 | 短期趋势 |
| `blast-furnace-1h` | 1小时均值 | 90天 | 中期分析 |
| `blast-furnace-1d` | 1天均值 | 365天 | 长期归档 |

降采样通过 InfluxDB Task 自动执行，在 `docker/influxdb/init-influxdb.sh` 中定义。

## 告警推送机制

### 三级告警

| 级别 | 颜色 | 触发条件 |
|------|------|----------|
| 黄色预警 | 🟡 | 单参数偏离正常值>20%，持续2分钟 |
| 橙色告警 | 🟠 | 炉况诊断为悬料或崩料 |
| 红色告警 | 🔴 | 管道行程 或 铁水温度<1400℃持续5分钟 |

### 消息队列保证送达

告警推送采用 Redis List 作为消息队列，确保不丢失：

```
告警生成 → Redis RPUSH(投递队列) → 消费线程 LPOP → 企业微信API
                                                    │
                                          失败 → RPUSH(重试) → 最多5次
                                                    │
                                          超限 → RPUSH(死信队列) → 7天过期
```

- **投递队列**：`bf:alarm:delivery_queue`，FIFO顺序处理
- **死信队列**：`bf:alarm:dead_letter`，超过5次重试后进入，保留7天
- **指数退避**：重试间隔 5s → 10s → 20s → 40s → 80s

## 前端静态资源优化

Nginx 配置了以下优化：

### Gzip 压缩

- 压缩级别：6
- 最小压缩阈值：256字节
- 覆盖类型：text/html, text/css, application/javascript, application/json, image/svg+xml

### 缓存策略

| 资源类型 | 缓存时间 | Cache-Control |
|----------|----------|---------------|
| JS/CSS/图片/字体 | 7天 | `public, immutable` |
| HTML | 不缓存 | `no-store, no-cache, must-revalidate` |

### 安全头

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Server Tokens: off`

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/data` | 接收传感器数据 |
| POST | `/api/modbus/poll` | 触发Modbus轮询 |
| GET | `/api/furnaces` | 获取高炉列表 |
| GET | `/api/furnace/{id}/current` | 获取当前传感器数据 |
| GET | `/api/furnace/{id}/history` | 获取历史数据（支持sensor_id和hours参数） |
| GET | `/api/furnace/{id}/diagnosis` | 获取诊断结果 |
| GET | `/api/alerts` | 获取告警列表（支持furnace_id和limit参数） |
| GET | `/api/system/status` | 获取系统模块状态 |
| POST | `/api/system/reload-weights` | 热重载诊断权重 |
| GET | `/api/config/weights` | 获取当前权重配置 |
| GET | `/api/health` | 健康检查 |

## 配置企业微信告警

1. 在企业微信中创建群机器人
2. 获取 Webhook URL
3. 设置环境变量启动：

```bash
export WECHAT_WEBHOOK_URL="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-actual-key"
docker compose up -d
```

## 故障排查

| 问题 | 排查方法 |
|------|----------|
| 后端无法启动 | `docker compose logs backend` 检查Redis/InfluxDB连接 |
| 前端无数据 | 浏览器F12查看Network，确认`/api/furnaces`返回正常 |
| 模拟器不连接 | 确认modbus-simulator容器正常运行：`docker compose logs modbus-simulator` |
| InfluxDB初始化失败 | 等待30秒后重启：`docker compose restart influxdb` |
| 企业微信不推送 | 检查WECHAT_WEBHOOK_URL环境变量，查看死信队列`bf:alarm:dead_letter` |
| 数据降采样不执行 | InfluxDB UI → Tasks 页面检查Task状态 |
