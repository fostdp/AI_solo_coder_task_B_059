from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime
import asyncio
import sys
import os
sys.path.insert(0, '..')
from config.settings import FURNACES, FASTAPI_HOST, FASTAPI_PORT
from modules.modbus_gateway import ModbusGateway
from modules.data_pipeline import DataPipeline
from modules.furnace_diagnoser import FurnaceDiagnoser
from modules.alarm_dispatcher import AlarmDispatcher
from modules.temp_forecaster import TempForecaster
from modules.quality_predictor import QualityPredictor
from modules.blowdown_manager import BlowdownManager
from modules.multifurnace_compare import MultiFurnaceCompare
from modules.constants import PUBSUB_CHANNELS

GRPC_HOST = os.environ.get("GRPC_HOST", "localhost")
GRPC_PORT = int(os.environ.get("GRPC_PORT", "50051"))
USE_GRPC = os.environ.get("USE_GRPC", "true").lower() == "true"
DB_PATH = os.environ.get("BLOWDOWN_DB_PATH", os.path.join(os.path.dirname(__file__), "data", "blowdown.db"))

app = FastAPI(title="Blast Furnace Monitoring System")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

modbus_gateway: Optional[ModbusGateway] = None
data_pipeline: Optional[DataPipeline] = None
furnace_diagnoser: Optional[FurnaceDiagnoser] = None
alarm_dispatcher: Optional[AlarmDispatcher] = None
temperature_predictor: Optional[TempForecaster] = None
quality_predictor: Optional[QualityPredictor] = None
blowdown_manager: Optional[BlowdownManager] = None
comparison_analyzer: Optional[MultiFurnaceCompare] = None

modules_started = False

class SensorData(BaseModel):
    furnace_id: str
    sensor_id: str
    location: str
    type: str
    value: float
    timestamp: str

async def init_modules():
    global modbus_gateway, data_pipeline, furnace_diagnoser, alarm_dispatcher
    global temperature_predictor, quality_predictor, blowdown_manager, comparison_analyzer
    global modules_started
    
    if modules_started:
        return
    
    try:
        print("[Main] Initializing modules...")
        
        modbus_gateway = ModbusGateway()
        data_pipeline = DataPipeline()
        furnace_diagnoser = FurnaceDiagnoser()
        alarm_dispatcher = AlarmDispatcher()
        
        temperature_predictor = TempForecaster(
            grpc_host=GRPC_HOST,
            grpc_port=GRPC_PORT,
            use_grpc=USE_GRPC
        )
        quality_predictor = QualityPredictor(
            use_grpc=USE_GRPC,
            grpc_host=GRPC_HOST,
            grpc_port=GRPC_PORT
        )
        blowdown_manager = BlowdownManager(
            db_path=DB_PATH
        )
        comparison_analyzer = MultiFurnaceCompare(data_pipeline)
        
        data_pipeline.start()
        furnace_diagnoser.start()
        alarm_dispatcher.start()
        blowdown_manager.start()
        comparison_analyzer.start()
        
        asyncio.create_task(modbus_gateway.start_background_polling(interval=10))
        
        modules_started = True
        print("[Main] All modules initialized successfully")
        
    except Exception as e:
        print(f"[Main] Error initializing modules: {e}")
        raise

async def process_batch_data(furnace_id: str, sensors: List[SensorData]):
    try:
        sensor_dicts = [s.dict() for s in sensors]
        
        if data_pipeline:
            cleaned_count = data_pipeline.process_raw_message(
                '{"furnace_id": "' + furnace_id + '", "data": ' + str(sensor_dicts).replace("'", '"') + '}'
            )
        
        if furnace_diagnoser:
            diagnosis = furnace_diagnoser.diagnose(furnace_id, sensor_dicts)
        
        if alarm_dispatcher and diagnosis:
            await alarm_dispatcher.evaluate_and_alert(furnace_id, sensor_dicts, diagnosis)
        
        return True
    except Exception as e:
        print(f"[Main] Error processing batch for {furnace_id}: {e}")
        return False

@app.post("/api/data")
async def receive_sensor_data(data: List[SensorData]):
    try:
        furnace_data: Dict[str, List[SensorData]] = {}
        for item in data:
            if item.furnace_id not in furnace_data:
                furnace_data[item.furnace_id] = []
            furnace_data[item.furnace_id].append(item)
        
        tasks = [
            process_batch_data(furnace_id, sensors)
            for furnace_id, sensors in furnace_data.items()
        ]
        await asyncio.gather(*tasks)
        
        return {"status": "success", "count": len(data), "furnaces": list(furnace_data.keys())}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/modbus/poll")
async def poll_modbus_data(host_map: Optional[Dict[str, str]] = None):
    if not modbus_gateway:
        raise HTTPException(status_code=503, detail="Modbus gateway not initialized")
    
    try:
        await modbus_gateway.poll_and_publish(host_map)
        return {"status": "success", "message": "Polling triggered"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/furnaces")
async def get_furnaces():
    return {"furnaces": FURNACES}

@app.get("/api/furnace/{furnace_id}/current")
async def get_current_data(furnace_id: str):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    try:
        if data_pipeline:
            result = data_pipeline.query_current(furnace_id)
            if result["sensors"]:
                return result
        
        if furnace_diagnoser:
            latest = data_pipeline.get_latest_data(furnace_id) if data_pipeline else {"sensors": []}
            if latest["sensors"]:
                return latest
        
        return {"furnace_id": furnace_id, "sensors": [], "note": "No data available"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/furnace/{furnace_id}/history")
async def get_history_data(furnace_id: str, sensor_id: Optional[str] = None, hours: int = 1):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not data_pipeline:
        raise HTTPException(status_code=503, detail="Data pipeline not initialized")
    
    try:
        return data_pipeline.query_history(furnace_id, sensor_id, hours)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/furnace/{furnace_id}/diagnosis")
async def get_diagnosis(furnace_id: str):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not furnace_diagnoser:
        raise HTTPException(status_code=503, detail="Diagnoser not initialized")
    
    try:
        if data_pipeline:
            latest = data_pipeline.get_latest_data(furnace_id)
            if latest["sensors"]:
                diagnosis = furnace_diagnoser.diagnose(furnace_id, latest["sensors"])
                return diagnosis
        
        cached = furnace_diagnoser.get_latest_diagnosis(furnace_id)
        if cached:
            return cached
        
        return {"furnace_id": furnace_id, "note": "No diagnosis available"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/alerts")
async def get_alerts(furnace_id: Optional[str] = None, limit: int = 50):
    if not alarm_dispatcher:
        raise HTTPException(status_code=503, detail="Alarm dispatcher not initialized")
    
    return alarm_dispatcher.get_alerts(furnace_id, limit)

@app.get("/api/system/status")
async def get_system_status():
    status = {
        "modules": {
            "modbus_gateway": modbus_gateway is not None and modbus_gateway._running,
            "data_pipeline": data_pipeline is not None and data_pipeline._running,
            "furnace_diagnoser": furnace_diagnoser is not None and furnace_diagnoser._running,
            "alarm_dispatcher": alarm_dispatcher is not None and alarm_dispatcher._running,
            "temp_forecaster": temperature_predictor is not None,
            "quality_predictor": quality_predictor is not None,
            "blowdown_manager": blowdown_manager is not None,
            "multifurnace_compare": comparison_analyzer is not None
        },
        "inference_service": {
            "use_grpc": USE_GRPC,
            "grpc_host": GRPC_HOST,
            "grpc_port": GRPC_PORT,
            "grpc_available": getattr(temperature_predictor, "_grpc_available", False) if temperature_predictor else False,
            "local_fallback_active": not getattr(temperature_predictor, "_grpc_available", False) if temperature_predictor and USE_GRPC else False
        },
        "pipeline_stats": data_pipeline.get_stats() if data_pipeline else None,
        "pubsub_channels": PUBSUB_CHANNELS,
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }
    return status

@app.post("/api/system/reload-weights")
async def reload_weights():
    if not furnace_diagnoser:
        raise HTTPException(status_code=503, detail="Diagnoser not initialized")
    
    furnace_diagnoser.reload_weights()
    return {"status": "success", "message": "Diagnosis weights reloaded"}

@app.get("/api/config/weights")
async def get_weights_config():
    if not furnace_diagnoser:
        raise HTTPException(status_code=503, detail="Diagnoser not initialized")
    
    weights = {}
    for furnace in FURNACES:
        weights[furnace] = furnace_diagnoser.weight_loader.get_weights(furnace)
    
    return {
        "default": furnace_diagnoser.weight_loader.get_weights("default"),
        "per_furnace": weights,
        "thresholds": furnace_diagnoser.thresholds
    }

@app.get("/api/health")
async def health_check():
    return {"status": "healthy", "modules": modules_started}

@app.get("/api/furnace/{furnace_id}/temperature-prediction")
async def get_temperature_prediction(furnace_id: str, location: str = "shaft", forecast_minutes: int = 60):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not temperature_predictor or not data_pipeline:
        raise HTTPException(status_code=503, detail="Prediction modules not initialized")
    
    try:
        history = data_pipeline.query_history(furnace_id, hours=24)
        result = temperature_predictor.predict_temperature(
            furnace_id, history, location, forecast_minutes
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/furnace/{furnace_id}/all-temperature-predictions")
async def get_all_temperature_predictions(furnace_id: str, forecast_minutes: int = 60):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not temperature_predictor or not data_pipeline:
        raise HTTPException(status_code=503, detail="Prediction modules not initialized")
    
    try:
        history = data_pipeline.query_history(furnace_id, hours=24)
        result = temperature_predictor.predict_all_locations(furnace_id, history, forecast_minutes)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/furnace/{furnace_id}/quality-prediction")
async def get_quality_prediction(furnace_id: str):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not quality_predictor or not data_pipeline:
        raise HTTPException(status_code=503, detail="Prediction modules not initialized")
    
    try:
        latest = data_pipeline.get_latest_data(furnace_id)
        sensors = latest.get("sensors", [])
        if not sensors:
            return {"furnace_id": furnace_id, "status": "no_data", "message": "No sensor data available"}
        
        result = quality_predictor.predict_quality(furnace_id, sensors)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class QualityFeedback(BaseModel):
    furnace_id: str
    actual_si: float
    actual_s: float

@app.post("/api/quality-prediction/feedback")
async def submit_quality_feedback(data: QualityFeedback):
    if not quality_predictor or not data_pipeline:
        raise HTTPException(status_code=503, detail="Prediction modules not initialized")
    
    try:
        latest = data_pipeline.get_latest_data(data.furnace_id)
        sensors = latest.get("sensors", [])
        quality_predictor.update_model(sensors, data.actual_si, data.actual_s)
        return {"status": "success", "message": "Quality model updated with feedback"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/furnace/{furnace_id}/blowdown/start")
async def start_blowdown(furnace_id: str, reason: str = "planned_maintenance", notes: str = ""):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not blowdown_manager:
        raise HTTPException(status_code=503, detail="Blowdown manager not initialized")
    
    current_temp = None
    if data_pipeline:
        latest = data_pipeline.get_latest_data(furnace_id)
        sensors = latest.get("sensors", [])
        taphole_temps = [s.get("value") for s in sensors
                        if s.get("type") == "temperature" and s.get("location") == "taphole"]
        if taphole_temps:
            current_temp = float(sum(taphole_temps) / len(taphole_temps))
    
    result = blowdown_manager.start_blowdown(furnace_id, reason, current_temp, notes)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result

@app.post("/api/furnace/{furnace_id}/blowdown/end")
async def end_blowdown(furnace_id: str, notes: str = ""):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not blowdown_manager:
        raise HTTPException(status_code=503, detail="Blowdown manager not initialized")
    
    result = blowdown_manager.end_blowdown(furnace_id, notes)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result

@app.get("/api/furnace/{furnace_id}/blowdown/status")
async def get_blowdown_status(furnace_id: str):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not blowdown_manager:
        raise HTTPException(status_code=503, detail="Blowdown manager not initialized")
    
    active = blowdown_manager.get_active_blowdown(furnace_id)
    history = blowdown_manager.get_blowdown_history(furnace_id)
    
    return {
        "furnace_id": furnace_id,
        "active_blowdown": active,
        "history": history
    }

@app.post("/api/furnace/{furnace_id}/blowdown/step-status")
async def update_blowdown_step(furnace_id: str, step_number: int, completed: bool = True):
    if not blowdown_manager:
        raise HTTPException(status_code=503, detail="Blowdown manager not initialized")
    
    return blowdown_manager.update_step_status(furnace_id, step_number, completed)

class BlowonResult(BaseModel):
    blowon_start_time: str
    actual_recovery_minutes: int
    planned_recovery_minutes: int
    planned_coke_addition_pct: float
    actual_coke_effect_temp: Optional[float] = None
    success: bool = True
    notes: str = ""

@app.post("/api/furnace/{furnace_id}/blowon/result")
async def record_blowon_result(furnace_id: str, result: BlowonResult):
    if furnace_id not in FURNACES:
        raise HTTPException(status_code=404, detail="Furnace not found")
    
    if not blowdown_manager:
        raise HTTPException(status_code=503, detail="Blowdown manager not initialized")
    
    try:
        res = blowdown_manager.record_blowon_result(
            furnace_id=furnace_id,
            blowon_start_time=result.blowon_start_time,
            actual_recovery_minutes=result.actual_recovery_minutes,
            planned_recovery_minutes=result.planned_recovery_minutes,
            planned_coke_addition_pct=result.planned_coke_addition_pct,
            actual_coke_effect_temp=result.actual_coke_effect_temp,
            success=result.success,
            notes=result.notes
        )
        if res.get("status") == "error":
            raise HTTPException(status_code=400, detail=res.get("message"))
        return res
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/comparison")
async def get_furnace_comparison(period: str = "daily"):
    if not comparison_analyzer or not data_pipeline:
        raise HTTPException(status_code=503, detail="Comparison analyzer not initialized")
    
    try:
        furnace_data = {}
        for furnace_id in FURNACES:
            latest = data_pipeline.get_latest_data(furnace_id)
            furnace_data[furnace_id] = latest.get("sensors", [])
        
        result = comparison_analyzer.compare_furnaces(furnace_data, period)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/comparison/trend")
async def get_comparison_trend(metric: str = "utilization_coefficient", hours: int = 24, normalize_by_cycle: bool = True):
    if not comparison_analyzer or not data_pipeline:
        raise HTTPException(status_code=503, detail="Comparison analyzer not initialized")
    
    try:
        all_history = {}
        for furnace_id in FURNACES:
            all_history[furnace_id] = data_pipeline.query_history(furnace_id, hours=hours)
        
        result = comparison_analyzer.get_multi_furnace_trend(
            all_history, metric, hours, normalize_by_cycle
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.on_event("startup")
async def startup_event():
    await init_modules()

@app.on_event("shutdown")
async def shutdown_event():
    print("[Main] Shutting down modules...")
    
    if modbus_gateway:
        modbus_gateway.stop()
    if data_pipeline:
        data_pipeline.stop()
    if furnace_diagnoser:
        furnace_diagnoser.stop()
    if alarm_dispatcher:
        alarm_dispatcher.stop()
    if blowdown_manager:
        blowdown_manager.stop()
    if comparison_analyzer:
        comparison_analyzer.stop()
    
    print("[Main] All modules shut down")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=FASTAPI_HOST, port=FASTAPI_PORT)
