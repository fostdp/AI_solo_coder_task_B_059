import asyncio
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
import sys
sys.path.insert(0, '..')
from config.settings import FURNACES, SENSORS_PER_FURNACE, MODBUS_PORTS

@dataclass
class ModbusConnection:
    furnace_id: str
    reader: Optional[asyncio.StreamReader] = None
    writer: Optional[asyncio.StreamWriter] = None
    last_used: datetime = None
    is_connected: bool = False
    lock: asyncio.Lock = None
    
    def __post_init__(self):
        self.lock = asyncio.Lock()

class ModbusConnectionPool:
    def __init__(self):
        self.connections: Dict[str, ModbusConnection] = {}
        for furnace in FURNACES:
            self.connections[furnace] = ModbusConnection(furnace_id=furnace)
        self._register_map = self._build_register_map()
    
    def _build_register_map(self) -> Dict[str, List[Tuple[int, str, str]]]:
        locations = ["shaft", "hearth", "tuyere", "taphole"]
        types = ["temperature", "pressure", "flow", "co", "co2"]
        register_map = {}
        
        for furnace in FURNACES:
            registers = []
            base_addr = (int(furnace[-1]) - 1) * 1000
            for i in range(SENSORS_PER_FURNACE):
                location = locations[i % len(locations)]
                sensor_type = types[i % len(types)]
                registers.append((base_addr + i, location, sensor_type))
            register_map[furnace] = registers
        
        return register_map
    
    async def _connect(self, furnace_id: str, host: str) -> bool:
        conn = self.connections[furnace_id]
        port = MODBUS_PORTS.get(furnace_id, 502)
        async with conn.lock:
            if conn.is_connected and conn.reader and conn.writer:
                return True
            
            try:
                conn.reader, conn.writer = await asyncio.open_connection(host, port)
                conn.is_connected = True
                conn.last_used = datetime.now()
                print(f"[Modbus] Connected to {furnace_id} at {host}:{port}")
                return True
            except Exception as e:
                print(f"[Modbus] Failed to connect {furnace_id}: {e}")
                conn.is_connected = False
                return False
    
    async def _disconnect(self, furnace_id: str):
        conn = self.connections[furnace_id]
        async with conn.lock:
            if conn.writer:
                try:
                    conn.writer.close()
                    await conn.writer.wait_closed()
                except:
                    pass
            conn.reader = None
            conn.writer = None
            conn.is_connected = False
    
    async def _build_read_holding_registers_pdu(self, start_addr: int, count: int) -> bytes:
        transaction_id = 0x0001
        protocol_id = 0x0000
        length = 6
        unit_id = 0x01
        function_code = 0x03
        
        return (
            transaction_id.to_bytes(2, 'big') +
            protocol_id.to_bytes(2, 'big') +
            length.to_bytes(2, 'big') +
            unit_id.to_bytes(1, 'big') +
            function_code.to_bytes(1, 'big') +
            start_addr.to_bytes(2, 'big') +
            count.to_bytes(2, 'big')
        )
    
    async def _parse_modbus_response(self, data: bytes, count: int) -> List[float]:
        if len(data) < 9:
            return []
        
        byte_count = data[8]
        values = []
        for i in range(count):
            if 9 + i * 2 + 1 < len(data):
                raw = int.from_bytes(data[9 + i * 2 : 11 + i * 2], 'big')
                value = raw / 10.0
                values.append(value)
        return values
    
    async def batch_read_sensors(self, furnace_id: str, host: str = "localhost") -> List[Dict]:
        if not await self._connect(furnace_id, host):
            return []
        
        conn = self.connections[furnace_id]
        registers = self._register_map[furnace_id]
        
        batch_size = 40
        all_values = []
        
        try:
            async with conn.lock:
                for batch_start in range(0, len(registers), batch_size):
                    batch = registers[batch_start : batch_start + batch_size]
                    start_addr = batch[0][0]
                    count = len(batch)
                    
                    pdu = await self._build_read_holding_registers_pdu(start_addr, count)
                    conn.writer.write(pdu)
                    await conn.writer.drain()
                    
                    response = await asyncio.wait_for(conn.reader.read(1024), timeout=5.0)
                    values = await self._parse_modbus_response(response, count)
                    all_values.extend(values)
                
                conn.last_used = datetime.now()
            
            sensor_data = []
            for i, (reg_addr, location, sensor_type) in enumerate(registers):
                if i < len(all_values):
                    value = all_values[i]
                else:
                    value = 0.0
                
                sensor_data.append({
                    "furnace_id": furnace_id,
                    "sensor_id": f"{furnace_id}_S{i:03d}",
                    "location": location,
                    "type": sensor_type,
                    "value": round(value, 2),
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                })
            
            return sensor_data
            
        except Exception as e:
            print(f"[Modbus] Error reading {furnace_id}: {e}")
            await self._disconnect(furnace_id)
            return []
    
    async def read_all_furnaces(self, host_map: Dict[str, str] = None) -> Dict[str, List[Dict]]:
        if host_map is None:
            host_map = {f: "localhost" for f in FURNACES}
        
        tasks = []
        for furnace_id in FURNACES:
            host = host_map.get(furnace_id, "localhost")
            task = self.batch_read_sensors(furnace_id, host)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        all_data = {}
        for i, furnace_id in enumerate(FURNACES):
            result = results[i]
            if isinstance(result, Exception):
                print(f"[Modbus] Exception for {furnace_id}: {result}")
                all_data[furnace_id] = []
            else:
                all_data[furnace_id] = result
        
        return all_data
    
    async def close_all(self):
        for furnace_id in FURNACES:
            await self._disconnect(furnace_id)
        print("[Modbus] All connections closed")
