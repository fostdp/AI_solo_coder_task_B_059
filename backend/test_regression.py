import sys
import os
import json
sys.path.insert(0, '.')
sys.path.insert(0, '..')

from datetime import datetime

def test_weight_config():
    print("=" * 60)
    print("TEST 1: WeightConfigLoader - YAML权重配置加载")
    print("=" * 60)
    
    try:
        from modules.weight_config import WeightConfigLoader, weight_config
        
        loader = WeightConfigLoader('../config/diagnosis_weights.yaml')
        
        default_weights = loader.get_weights('default')
        print(f"  Default weights: {default_weights}")
        assert abs(sum(default_weights.values()) - 1.0) < 0.001, "Default weights sum != 1.0"
        
        bf1_weights = loader.get_weights('BF1')
        bf2_weights = loader.get_weights('BF2')
        bf3_weights = loader.get_weights('BF3')
        bf4_weights = loader.get_weights('BF4')
        
        print(f"  BF1 weights: {bf1_weights}")
        print(f"  BF2 weights: {bf2_weights}")
        print(f"  BF3 weights: {bf3_weights}")
        print(f"  BF4 weights: {bf4_weights}")
        
        assert bf2_weights['tuyere_temp_distribution'] == 0.35, "BF2 tuyere weight should be 0.35"
        assert bf4_weights['gas_utilization'] == 0.30, "BF4 gas weight should be 0.30"
        
        thresholds = loader.get_thresholds()
        print(f"  Thresholds loaded: {list(thresholds.keys())}")
        assert 'tuyere_temp' in thresholds, "Missing tuyere_temp thresholds"
        
        assert loader.validate_weights(), "Weights validation failed"
        
        print("  ✅ PASSED: WeightConfigLoader works correctly")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_diagnosis_engine():
    print("\n" + "=" * 60)
    print("TEST 2: FurnaceDiagnoser - 四维度评分算法")
    print("=" * 60)
    
    try:
        from modules.furnace_diagnoser import FurnaceDiagnoser
        
        diagnoser = FurnaceDiagnoser(
            weight_config_path='../config/diagnosis_weights.yaml',
            redis_host='localhost'
        )
        
        normal_sensors = []
        locations = ['shaft', 'hearth', 'tuyere', 'taphole']
        types = ['temperature', 'pressure', 'flow', 'co', 'co2']
        
        for i in range(80):
            loc = locations[i % 4]
            typ = types[i % 5]
            
            if typ == 'temperature':
                if loc == 'tuyere':
                    val = 2000 + i * 0.5
                elif loc == 'taphole':
                    val = 1450
                elif loc == 'shaft':
                    val = 1200
                else:
                    val = 1500
            elif typ == 'pressure':
                val = 200 if loc == 'hearth' else 180
            elif typ == 'flow':
                val = 1000
            elif typ == 'co':
                val = 25
            elif typ == 'co2':
                val = 18
            
            normal_sensors.append({
                'furnace_id': 'BF1',
                'sensor_id': f'BF1_S{i:03d}',
                'location': loc,
                'type': typ,
                'value': val
            })
        
        print("  Testing normal condition...")
        result = diagnoser.diagnose('BF1', normal_sensors)
        print(f"    Condition: {result['condition_cn']}")
        print(f"    Total score: {result['total_score']}")
        print(f"    Weights used: {result['weights_used']}")
        print(f"    Data completeness: {result['data_completeness']['overall']}%")
        assert result['condition'] == 'normal', f"Expected normal, got {result['condition']}"
        assert result['data_completeness']['overall'] > 80, "Completeness should be > 80%"
        
        abnormal_sensors = normal_sensors.copy()
        for s in abnormal_sensors:
            if s['type'] == 'temperature' and s['location'] == 'tuyere':
                s['value'] = 1600 + s['sensor_id'].count('1') * 50
            elif s['type'] == 'pressure' and s['location'] == 'hearth':
                s['value'] = 150
        
        print("  Testing abnormal condition...")
        result2 = diagnoser.diagnose('BF2', abnormal_sensors)
        print(f"    Condition: {result2['condition_cn']}")
        print(f"    Total score: {result2['total_score']}")
        print(f"    Weights used (BF2): {result2['weights_used']}")
        
        print("  Testing missing data resilience...")
        partial_sensors = normal_sensors[:20]
        result3 = diagnoser.diagnose('BF3', partial_sensors)
        print(f"    Condition: {result3['condition_cn']}")
        print(f"    Total score: {result3['total_score']}")
        print(f"    Data completeness: {result3['data_completeness']['overall']}%")
        assert 'error' not in result3, "Should not throw error on partial data"
        
        print("  ✅ PASSED: FurnaceDiagnoser works correctly")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_constants():
    print("\n" + "=" * 60)
    print("TEST 3: Constants - 系统常量定义")
    print("=" * 60)
    
    try:
        from modules import constants
        
        print(f"  PubSub channels: {json.dumps(constants.PUBSUB_CHANNELS, indent=4)}")
        assert 'raw_sensor_data' in constants.PUBSUB_CHANNELS
        assert 'cleaned_sensor_data' in constants.PUBSUB_CHANNELS
        assert 'diagnosis_result' in constants.PUBSUB_CHANNELS
        assert 'alarm_event' in constants.PUBSUB_CHANNELS
        
        print(f"  Condition names: {constants.CONDITION_NAMES_CN}")
        assert len(constants.CONDITION_NAMES_CN) == 4
        
        print(f"  Alert levels: {constants.ALERT_LEVELS}")
        assert 'yellow' in constants.ALERT_LEVELS
        assert 'orange' in constants.ALERT_LEVELS
        assert 'red' in constants.ALERT_LEVELS
        
        print(f"  Expected counts: {constants.EXPECTED_COUNTS}")
        assert constants.EXPECTED_COUNTS['tuyere_temp'] == 20
        
        print("  ✅ PASSED: Constants defined correctly")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_data_pipeline_cleaning():
    print("\n" + "=" * 60)
    print("TEST 4: DataPipeline - 数据清洗逻辑")
    print("=" * 60)
    
    try:
        from modules.data_pipeline import DataPipeline
        
        pipeline = DataPipeline(
            redis_host='localhost',
            influxdb_url='http://localhost:8086',
            influxdb_token='test-token',
            influxdb_org='test-org',
            influxdb_bucket='test-bucket'
        )
        
        valid_reading = {
            'furnace_id': 'BF1',
            'sensor_id': 'BF1_S001',
            'location': 'shaft',
            'type': 'temperature',
            'value': 1550.0,
            'timestamp': datetime.utcnow().isoformat() + 'Z',
            'raw_value': 15500,
            'register_addr': 1
        }
        
        print("  Testing validation...")
        assert pipeline._validate_sensor_reading(valid_reading) == True, "Valid reading should pass"
        
        invalid_reading = valid_reading.copy()
        invalid_reading['value'] = 5000.0
        assert pipeline._validate_sensor_reading(invalid_reading) == False, "Out of range should fail"
        
        missing_field = valid_reading.copy()
        del missing_field['sensor_id']
        assert pipeline._validate_sensor_reading(missing_field) == False, "Missing field should fail"
        
        print("  Testing cleaning...")
        cleaned = pipeline._clean_sensor_reading(valid_reading)
        assert 'raw_value' not in cleaned, "raw_value should be removed"
        assert 'register_addr' not in cleaned, "register_addr should be removed"
        assert 'quality' in cleaned, "quality should be added"
        assert cleaned['quality'] == 100, "Normal value should have quality 100"
        
        print("  Testing quality calculation...")
        bad_reading = valid_reading.copy()
        bad_reading['value'] = 1300.0
        q = pipeline._calculate_quality(bad_reading)
        print(f"    Bad value quality: {q}")
        assert q < 100, "Abnormal value should have lower quality"
        
        stats = pipeline.get_stats()
        print(f"  Initial stats: {stats}")
        
        print("  ✅ PASSED: DataPipeline cleaning logic works")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_alarm_dispatcher_logic():
    print("\n" + "=" * 60)
    print("TEST 5: AlarmDispatcher - 告警评估逻辑")
    print("=" * 60)
    
    try:
        from modules.alarm_dispatcher import AlarmDispatcher
        from config.settings import SENSOR_NORMAL_RANGES
        
        dispatcher = AlarmDispatcher(
            webhook_url='https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-key-here',
            redis_host='localhost'
        )
        
        normal_sensor = {
            'sensor_id': 'BF1_S001',
            'type': 'temperature',
            'value': 1550.0
        }
        
        print("  Testing single parameter check...")
        assert dispatcher._check_single_parameter(normal_sensor) == False
        
        bad_sensor = normal_sensor.copy()
        bad_sensor['value'] = 2000.0
        result = dispatcher._check_single_parameter(bad_sensor)
        print(f"    Bad sensor (>20% deviation): {result}")
        assert result == True, "Should detect >20% deviation"
        
        print("  Testing hot metal temp check...")
        sensors = [
            {'location': 'taphole', 'type': 'temperature', 'value': 1450.0},
            {'location': 'taphole', 'type': 'temperature', 'value': 1440.0}
        ]
        assert dispatcher._check_hot_metal_temp(sensors) == False, "Normal temp should pass"
        
        sensors2 = [
            {'location': 'taphole', 'type': 'temperature', 'value': 1390.0},
            {'location': 'taphole', 'type': 'temperature', 'value': 1380.0}
        ]
        assert dispatcher._check_hot_metal_temp(sensors2) == True, "Low temp should trigger"
        
        normal_diagnosis = {
            'furnace_id': 'BF1',
            'condition': 'normal',
            'condition_cn': '顺行',
            'total_score': 85.0,
            'data_completeness': {'overall': 95.0}
        }
        
        alerts = dispatcher.get_alerts()
        print(f"  Initial alerts count: {alerts['total']}")
        
        print("  Testing store alert...")
        test_alert = {
            'furnace_id': 'BF1',
            'level': 'yellow',
            'level_name': '黄色预警',
            'message': 'Test alert',
            'timestamp': datetime.now().isoformat()
        }
        dispatcher._store_alert(test_alert)
        
        alerts2 = dispatcher.get_alerts(limit=5)
        print(f"  After storing: {alerts2['total']} alerts")
        assert alerts2['total'] >= 1, "Alert should be stored"
        
        print("  ✅ PASSED: AlarmDispatcher logic works")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_modbus_gateway_structure():
    print("\n" + "=" * 60)
    print("TEST 6: ModbusGateway - 连接管理结构")
    print("=" * 60)
    
    try:
        from modules.modbus_gateway import ModbusGateway
        
        gateway = ModbusGateway(redis_host='localhost')
        
        print(f"  Furnaces: {list(gateway.connections.keys())}")
        assert len(gateway.connections) == 4, "Should have 4 connections"
        
        for furnace_id, conn in gateway.connections.items():
            print(f"    {furnace_id}: lock={conn.lock is not None}, connected={conn.is_connected}")
            assert conn.lock is not None, f"{furnace_id} should have lock"
        
        register_map = gateway._build_register_map()
        print(f"  Register map size: BF1 has {len(register_map['BF1'])} registers")
        assert len(register_map['BF1']) == 80, "BF1 should have 80 registers"
        
        pdu = gateway._build_read_pdu(0, 40)
        print(f"  PDU length: {len(pdu)} bytes")
        assert len(pdu) == 12, "Modbus PDU should be 12 bytes"
        
        print("  ✅ PASSED: ModbusGateway structure correct")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_main_api_structure():
    print("\n" + "=" * 60)
    print("TEST 7: Main API - 接口结构验证")
    print("=" * 60)
    
    try:
        import importlib.util
        import os
        
        main_path = os.path.join(os.path.dirname(__file__), 'main.py')
        spec = importlib.util.spec_from_file_location("main", main_path)
        main_module = importlib.util.module_from_spec(spec)
        
        import sys
        sys.modules['main'] = main_module
        
        import types
        fake_app = types.SimpleNamespace()
        fake_app.add_middleware = lambda *a, **kw: None
        fake_app.on_event = lambda *a, **kw: (lambda f: f)
        
        original_fastapi = __import__('fastapi')
        original_app = original_fastapi.FastAPI
        
        def mock_fastapi(*args, **kwargs):
            return fake_app
        
        original_fastapi.FastAPI = mock_fastapi
        
        original_uvicorn = __import__('uvicorn', fromlist=['run'])
        mock_run = lambda *a, **kw: None
        original_uvicorn.run = mock_run
        
        try:
            spec.loader.exec_module(main_module)
            
            routes = []
            for name in dir(main_module):
                if name.startswith(('get_', 'post_', 'receive_', 'poll_', 'health_')):
                    routes.append(name)
            
            print(f"  API endpoints found: {len(routes)}")
            expected = [
                'receive_sensor_data',
                'poll_modbus_data',
                'get_furnaces',
                'get_current_data',
                'get_history_data',
                'get_diagnosis',
                'get_alerts',
                'get_system_status',
                'reload_weights',
                'get_weights_config',
                'health_check'
            ]
            for exp in expected:
                assert exp in routes, f"Missing endpoint: {exp}"
                print(f"    ✅ {exp}")
            
            assert hasattr(main_module, 'init_modules'), "Missing init_modules"
            assert hasattr(main_module, 'process_batch_data'), "Missing process_batch_data"
            
            print("  ✅ PASSED: Main API structure correct")
            return True
        finally:
            original_fastapi.FastAPI = original_app
            original_uvicorn.run = mock_run
            
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_frontend_js_syntax():
    print("\n" + "=" * 60)
    print("TEST 8: Frontend JS - 语法和结构验证")
    print("=" * 60)
    
    try:
        import os
        
        js_files = [
            '../frontend/js/furnace_profile.js',
            '../frontend/js/thumbnail_manager.js',
            '../frontend/js/app.js'
        ]
        
        for js_file in js_files:
            if os.path.exists(js_file):
                with open(js_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                filename = os.path.basename(js_file)
                
                if filename == 'furnace_profile.js':
                    assert 'FurnaceProfile' in content, "Missing FurnaceProfile module"
                    assert 'drawFurnaceCanvas' in content, "Missing drawFurnaceCanvas"
                    assert 'drawTrendChart' in content, "Missing drawTrendChart"
                    assert 'seededRandom' in content, "Missing seededRandom for stable positions"
                    print(f"    ✅ {filename}: FurnaceProfile module OK")
                
                elif filename == 'thumbnail_manager.js':
                    assert 'ThumbnailManager' in content, "Missing ThumbnailManager module"
                    assert 'drawAllThumbnails' in content, "Missing drawAllThumbnails"
                    assert 'drawSingleFurnace' in content, "Missing drawSingleFurnace"
                    assert 'clip' in content, "Missing clip for single canvas drawing"
                    print(f"    ✅ {filename}: ThumbnailManager module OK")
                
                elif filename == 'app.js':
                    assert 'App' in content, "Missing App module"
                    assert 'loadFurnaceData' in content, "Missing loadFurnaceData"
                    assert 'onFurnaceSelected' in content, "Missing onFurnaceSelected"
                    assert 'DOMContentLoaded' in content, "Missing DOMContentLoaded handler"
                    print(f"    ✅ {filename}: App module OK")
            else:
                print(f"    ⚠️  {js_file} not found")
        
        html_file = '../frontend/index.html'
        if os.path.exists(html_file):
            with open(html_file, 'r', encoding='utf-8') as f:
                html = f.read()
            
            assert 'furnace_profile.js' in html, "Missing furnace_profile.js include"
            assert 'thumbnail_manager.js' in html, "Missing thumbnail_manager.js include"
            assert 'app.js' in html, "Missing app.js include"
            assert 'css/style.css' in html, "Missing css include"
            print("    ✅ index.html: All JS/CSS includes present")
        
        print("  ✅ PASSED: Frontend JS structure correct")
        return True
    except Exception as e:
        print(f"  ❌ FAILED: {e}")
        import traceback
        traceback.print_exc()
        return False

def run_all_tests():
    print("\n" + "=" * 60)
    print("[START] 功能回归测试启动")
    print("=" * 60)
    print(f"测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    tests = [
        test_weight_config,
        test_diagnosis_engine,
        test_constants,
        test_data_pipeline_cleaning,
        test_alarm_dispatcher_logic,
        test_modbus_gateway_structure,
        test_main_api_structure,
        test_frontend_js_syntax
    ]
    
    results = []
    for test in tests:
        result = test()
        results.append(result)
    
    print("\n" + "=" * 60)
    print("📊 测试结果汇总")
    print("=" * 60)
    
    passed = sum(results)
    total = len(results)
    
    for i, (test, result) in enumerate(zip(tests, results)):
        status = "✅ PASSED" if result else "❌ FAILED"
        print(f"  {i+1}. {test.__name__}: {status}")
    
    print("\n" + "-" * 60)
    print(f"总通过率: {passed}/{total} ({passed/total*100:.1f}%)")
    
    if passed == total:
        print("[OK] 所有测试通过！功能回归测试成功。")
        return True
    else:
        print(f"[WARN] {total - passed} 个测试失败，请检查。")
        return False

if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    success = run_all_tests()
    sys.exit(0 if success else 1)
