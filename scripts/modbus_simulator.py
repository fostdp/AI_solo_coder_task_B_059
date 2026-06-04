import asyncio
import random
import os
import yaml
from datetime import datetime


def load_config():
    config_path = os.environ.get("CONFIG_FILE", "config/simulator_config.yaml")
    
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
        print(f"[Config] Loaded from {config_path}")
        return config

    return {
        "furnace_count": int(os.environ.get("FURNACE_COUNT", "4")),
        "sensors_per_furnace": int(os.environ.get("SENSORS_PER_FURNACE", "80")),
        "poll_interval_seconds": int(os.environ.get("POLL_INTERVAL", "10")),
        "base_port": int(os.environ.get("BASE_PORT", "502")),
        "furnaces": None,
        "normal_ranges": {
            "temperature": {
                "shaft": {"base": 1200, "variation_pct": 5},
                "hearth": {"base": 1500, "variation_pct": 5},
                "tuyere": {"base": 2000, "variation_pct": 5},
                "taphole": {"base": 1450, "variation_pct": 5},
            },
            "pressure": {
                "shaft": {"base": 180, "variation_pct": 5},
                "hearth": {"base": 220, "variation_pct": 5},
                "tuyere": {"base": 250, "variation_pct": 5},
                "taphole": {"base": 200, "variation_pct": 5},
            },
            "flow": {
                "shaft": {"base": 900, "variation_pct": 5},
                "hearth": {"base": 1000, "variation_pct": 5},
                "tuyere": {"base": 1100, "variation_pct": 5},
                "taphole": {"base": 950, "variation_pct": 5},
            },
            "co": {
                "shaft": {"base": 25, "variation_pct": 5},
                "hearth": {"base": 22, "variation_pct": 5},
                "tuyere": {"base": 28, "variation_pct": 5},
                "taphole": {"base": 24, "variation_pct": 5},
            },
            "co2": {
                "shaft": {"base": 15, "variation_pct": 5},
                "hearth": {"base": 18, "variation_pct": 5},
                "tuyere": {"base": 12, "variation_pct": 5},
                "taphole": {"base": 16, "variation_pct": 5},
            },
        },
        "abnormal_overrides": {
            "temperature": {
                "tuyere": {"multiplier": [1.15, 1.25]},
                "shaft": {"multiplier": [0.85, 0.95]},
            },
            "pressure": {
                "hearth": {"multiplier": [1.10, 1.20]},
            },
            "flow": {
                "hearth": {"multiplier": [0.80, 0.90]},
            },
        },
        "sensor_locations": ["shaft", "hearth", "tuyere", "taphole"],
        "sensor_types": ["temperature", "pressure", "flow", "co", "co2"],
    }


class ModbusSimulator:
    def __init__(self, furnace_id: str, port: int, config: dict):
        self.furnace_id = furnace_id
        self.port = port
        self.config = config
        self.registers = [0] * 4000
        self.abnormal = False
        self.update_task = None
        
        furnace_cfg = (config.get("furnaces") or {}).get(furnace_id, {})
        self.abnormal_prob = furnace_cfg.get("abnormal_probability", 0.10)
        self.abnormal_duration = furnace_cfg.get("abnormal_duration_cycles", 12)
        self.sensors_count = config.get("sensors_per_furnace", 80)
        self.poll_interval = config.get("poll_interval_seconds", 10)
        
        self.normal_ranges = config.get("normal_ranges", {})
        self.abnormal_overrides = config.get("abnormal_overrides", {})
        self.sensor_locations = config.get("sensor_locations", ["shaft", "hearth", "tuyere", "taphole"])
        self.sensor_types = config.get("sensor_types", ["temperature", "pressure", "flow", "co", "co2"])
        
        self.base_addr = (int(furnace_id[-1]) - 1) * 1000
    
    def _get_normal_value(self, sensor_type: str, location: str) -> float:
        type_ranges = self.normal_ranges.get(sensor_type, {})
        loc_range = type_ranges.get(location, {})
        base = loc_range.get("base", 100)
        variation_pct = loc_range.get("variation_pct", 5) / 100.0
        return base * random.uniform(1 - variation_pct, 1 + variation_pct)
    
    def _apply_abnormal(self, value: float, sensor_type: str, location: str) -> float:
        type_overrides = self.abnormal_overrides.get(sensor_type, {})
        loc_override = type_overrides.get(location)
        
        if loc_override:
            multiplier_range = loc_override.get("multiplier", [1.0, 1.0])
            multiplier = random.uniform(multiplier_range[0], multiplier_range[1])
            return value * multiplier
        
        return value
    
    def generate_values(self):
        for i in range(self.sensors_count):
            location = self.sensor_locations[i % len(self.sensor_locations)]
            sensor_type = self.sensor_types[i % len(self.sensor_types)]
            
            value = self._get_normal_value(sensor_type, location)
            
            if self.abnormal:
                value = self._apply_abnormal(value, sensor_type, location)
            
            raw_value = int(value * 10)
            self.registers[self.base_addr + i] = raw_value & 0xFFFF
    
    async def update_loop(self):
        abnormal_start = 0
        cycle_count = 0
        
        while True:
            cycle_count += 1
            
            if random.random() < self.abnormal_prob and not self.abnormal:
                self.abnormal = True
                abnormal_start = cycle_count
                print(f"  [{self.furnace_id}] Simulating abnormal condition")
            
            self.generate_values()
            
            if self.abnormal and cycle_count - abnormal_start > self.abnormal_duration:
                self.abnormal = False
                print(f"  [{self.furnace_id}] Abnormal condition cleared")
            
            await asyncio.sleep(self.poll_interval)
    
    async def handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        addr = writer.get_extra_info("peername")
        print(f"[{self.furnace_id}] Client connected: {addr}")
        
        try:
            while True:
                data = await reader.read(1024)
                if not data:
                    break
                
                if len(data) < 12:
                    continue
                
                transaction_id = data[0:2]
                protocol_id = data[2:4]
                unit_id = data[6]
                function_code = data[7]
                
                if function_code == 0x03:
                    start_addr = int.from_bytes(data[8:10], "big")
                    reg_count = int.from_bytes(data[10:12], "big")
                    
                    values = []
                    for i in range(reg_count):
                        reg_idx = start_addr - self.base_addr + i
                        if 0 <= reg_idx < len(self.registers):
                            values.append(self.registers[start_addr - self.base_addr + i])
                        else:
                            values.append(0)
                    
                    byte_count = reg_count * 2
                    response = (
                        transaction_id
                        + protocol_id
                        + (3 + byte_count).to_bytes(2, "big")
                        + unit_id.to_bytes(1, "big")
                        + function_code.to_bytes(1, "big")
                        + byte_count.to_bytes(1, "big")
                    )
                    for v in values:
                        response += v.to_bytes(2, "big")
                    
                    writer.write(response)
                    await writer.drain()
                else:
                    response = (
                        transaction_id
                        + protocol_id
                        + (3).to_bytes(2, "big")
                        + unit_id.to_bytes(1, "big")
                        + (function_code | 0x80).to_bytes(1, "big")
                        + b"\x01"
                    )
                    writer.write(response)
                    await writer.drain()
        
        except Exception as e:
            print(f"[{self.furnace_id}] Connection error: {e}")
        finally:
            print(f"[{self.furnace_id}] Client disconnected: {addr}")
            writer.close()
            try:
                await writer.wait_closed()
            except:
                pass
    
    async def start(self):
        self.generate_values()
        self.update_task = asyncio.create_task(self.update_loop())
        
        server = await asyncio.start_server(
            self.handle_connection, "0.0.0.0", self.port
        )
        
        print(
            f"[{self.furnace_id}] Modbus TCP server started on port {self.port} "
            f"({self.sensors_count} sensors, {self.poll_interval}s interval)"
        )
        
        async with server:
            await server.serve_forever()


async def main():
    config = load_config()
    
    print("=" * 60)
    print("Modbus TCP Simulator - Blast Furnace System")
    print("=" * 60)
    print(f"Furnace count:        {config.get('furnace_count', 4)}")
    print(f"Sensors per furnace:  {config.get('sensors_per_furnace', 80)}")
    print(f"Poll interval:        {config.get('poll_interval_seconds', 10)}s")
    print(f"Base port:            {config.get('base_port', 502)}")
    print()
    
    furnace_count = config.get("furnace_count", 4)
    base_port = config.get("base_port", 502)
    furnace_configs = config.get("furnaces")
    
    simulators = []
    tasks = []
    
    for i in range(furnace_count):
        furnace_id = f"BF{i + 1}"
        port = base_port + i
        
        if furnace_configs and furnace_id in furnace_configs:
            port = base_port + furnace_configs[furnace_id].get("port_offset", i)
        
        sim = ModbusSimulator(furnace_id, port, config)
        simulators.append(sim)
        tasks.append(asyncio.create_task(sim.start()))
    
    print("All simulators started. Press Ctrl+C to stop.\n")
    
    try:
        await asyncio.gather(*tasks)
    except KeyboardInterrupt:
        print("\nShutting down...")
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        print("All simulators stopped.")


if __name__ == "__main__":
    asyncio.run(main())
