import yaml
import os
from typing import Dict, Any, Optional
import sys
sys.path.insert(0, '..')
from config.settings import FURNACES

class WeightConfigLoader:
    def __init__(self, config_path: str = None):
        if config_path is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            config_path = os.path.join(base_dir, 'config', 'diagnosis_weights.yaml')
        self.config_path = config_path
        self._config = None
        self._weights_cache: Dict[str, Dict[str, float]] = {}
        self._thresholds: Dict[str, Any] = {}
        self._load_config()
    
    def _load_config(self):
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                self._config = yaml.safe_load(f)
            
            self._thresholds = self._config.get('scoring_thresholds', {})
            
            default_weights = self._config.get('default', {})
            self._weights_cache['default'] = default_weights
            
            for furnace in FURNACES:
                if furnace in self._config:
                    self._weights_cache[furnace] = self._config[furnace]
                else:
                    self._weights_cache[furnace] = default_weights.copy()
            
            print(f"[Config] Loaded diagnosis weights from {self.config_path}")
        except Exception as e:
            print(f"[Config] Error loading weights config: {e}")
            self._config = {}
            self._weights_cache = {
                'default': {
                    "tuyere_temp_distribution": 0.30,
                    "shaft_pressure_gradient": 0.25,
                    "gas_utilization": 0.25,
                    "hot_metal_temp": 0.20
                }
            }
            for furnace in FURNACES:
                self._weights_cache[furnace] = self._weights_cache['default'].copy()
    
    def get_weights(self, furnace_id: str) -> Dict[str, float]:
        return self._weights_cache.get(furnace_id, self._weights_cache['default']).copy()
    
    def get_thresholds(self) -> Dict[str, Any]:
        return self._thresholds
    
    def reload(self):
        self._load_config()
    
    def validate_weights(self, furnace_id: Optional[str] = None) -> bool:
        if furnace_id:
            weights = self.get_weights(furnace_id)
            total = sum(weights.values())
            return abs(total - 1.0) < 0.001
        else:
            for fid in FURNACES:
                if not self.validate_weights(fid):
                    return False
            return True

weight_config = WeightConfigLoader()

__all__ = ['WeightConfigLoader', 'weight_config']
