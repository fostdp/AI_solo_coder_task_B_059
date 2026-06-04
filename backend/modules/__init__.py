from . import constants
from .weight_config import WeightConfigLoader, weight_config

__all__ = [
    "constants",
    "WeightConfigLoader", 
    "weight_config"
]

def __getattr__(name):
    if name == "ModbusGateway":
        from .modbus_gateway import ModbusGateway
        return ModbusGateway
    elif name == "DataPipeline":
        from .data_pipeline import DataPipeline
        return DataPipeline
    elif name == "FurnaceDiagnoser":
        from .furnace_diagnoser import FurnaceDiagnoser
        return FurnaceDiagnoser
    elif name == "AlarmDispatcher":
        from .alarm_dispatcher import AlarmDispatcher
        return AlarmDispatcher
    elif name == "TemperaturePredictor":
        from .temperature_predictor import TemperaturePredictor
        return TemperaturePredictor
    elif name == "QualityPredictor":
        from .quality_predictor import QualityPredictor
        return QualityPredictor
    elif name == "BlowdownManager":
        from .blowdown_manager import BlowdownManager
        return BlowdownManager
    elif name == "ComparisonAnalyzer":
        from .comparison_analyzer import ComparisonAnalyzer
        return ComparisonAnalyzer
    raise AttributeError(f"module 'modules' has no attribute '{name}'")
