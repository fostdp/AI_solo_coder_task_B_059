import asyncio
import json
import redis
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from dataclasses import dataclass
import sys
sys.path.insert(0, '..')
from config.settings import FURNACES, SENSORS_PER_FURNACE, MODBUS_PORTS
from .constants import PUBSUB_CHANNELS, SENSOR_LOCATIONS, SENSOR_TYPES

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

class ModbusGateway:
    def __init__(self, redis_host: str = "localhost", redis_port: int = 6379):
        self.connections: Dict[str, ModbusConnection] = {}
        for furnace in FURNACES:
            self.connections[furnace] = ModbusConnection(furnace_id=furnace)
        self._register_map = self._build_register_map()
        
        self.redis_client = redis.Redis(
            host=redis_host,
            port=redis_port,
            db=0,
            decode_responses=True
        )
        self._running = False
    
    def _build_register_map(self) -> Dict[str, List[Tuple[int, str, str]]]:
        register_map = {}
        
        for furnace in FURNACES:
            registers = []
            base_addr = (int(furnace[-1]) - 1) * 1000
            for i in range(SENSORS_PER_FURNACE):
                location = SENSOR_LOCATIONS[i % len(SENSOR_LOCATIONS)]
                sensor_type = SENSOR_TYPES[i % len(SENSOR_TYPES)]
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
                print(f"[ModbusGateway] Connected to {furnace_id} at {host}:{port}")
                return True
            except Exception as e:
                print(f"[ModbusGateway] Failed to connect {furnace_id}: {e}")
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
    
    async def _build_read_pdu(self, start_addr: int, count: int) -> bytes:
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
    
    async def _parse_response(self, data: bytes, count: int) -> List[float]:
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
    
    async def batch_read(self, furnace_id: str, host: str = "localhost") -> List[Dict]:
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
                    
                    pdu = await self._build_read_pdu(start_addr, count)
                    conn.writer.write(pdu)
                    await conn.writer.drain()
                    
                    response = await asyncio.wait_for(conn.reader.read(1024), timeout=5.0)
                    values = await self._parse_response(response, count)
                    all_values.extend(values)
                
                conn.last_used = datetime.now()
            
            sensor_data = []
            for i, (reg_addr, location, sensor_type) in enumerate(registers):
                value = all_values[i] if i < len(all_values) else 0.0
                sensor_data.append({
                    "furnace_id": furnace_id,
                    "sensor_id": f"{furnace_id}_S{i:03d}",
                    "location": location,
                    "type": sensor_type,
                    "value": round(value, 2),
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "raw_value": value,
                    "register_addr": reg_addr
                })
            
            return sensor_data
            
        except Exception as e:
            print(f"[ModbusGateway] Error reading {furnace_id}: {e}")
            await self._disconnect(furnace_id)
            return []
    
    async def publish_to_redis(self, furnace_id: str, sensor_data: List[Dict]):
        if not sensor_data:
            return
        
        message = {
            "furnace_id": furnace_id,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "sensor_count": len(sensor_data),
            "data": sensor_data
        }
        
        try:
            self.redis_client.publish(
                PUBSUB_CHANNELS["raw_sensor_data"],
                json.dumps(message)
            )
            print(f"[ModbusGateway] Published {len(sensor_data)} readings for {furnace_id}")
        except Exception as e:
            print(f"[ModbusGateway] Redis publish error for {furnace_id}: {e}")
    
    async def poll_and_publish(self, host_map: Dict[str, str] = None):
        if host_map is None:
            host_map = {f: "localhost" for f in FURNACES}
        
        tasks = []
        for furnace_id in FURNACES:
            host = host_map.get(furnace_id, "localhost")
            task = self.batch_read(furnace_id, host)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for i, furnace_id in enumerate(FURNACES):
            result = results[i]
            if isinstance(result, Exception):
                print(f"[ModbusGateway] Exception for {furnace_id}: {result}")
            elif result:
                await self.publish_to_redis(furnace_id, result)
    
    async def start_background_polling(self, interval: int = 10):
        self._running = True
        print(f"[ModbusGateway] Starting background polling (interval: {interval}s)...")
        
        while self._running:
            try:
                await self.poll_and_publish()
            except Exception as e:
                print(f"[ModbusGateway] Background poll error: {e}")
            await asyncio.sleep(interval)
    
    def stop(self):
        self._running = False
        for furnace_id in FURNACES:
            asyncio.create_task(self._disconnect(furnace_id))
        self.redis_client.close()
        print("[ModbusGateway] Stopped")
