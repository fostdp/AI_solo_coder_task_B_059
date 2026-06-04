import unittest
import sys
import time
from datetime import datetime

print("=" * 80)
print("钢铁厂高炉炉况诊断与预警系统 - 重构后完整测试套件")
print("=" * 80)
print(f"开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print("=" * 80)
print()

test_files = [
    ("test_new_features.py", "原有功能测试（153个）"),
    ("test_inference_service.py", "gRPC推理服务测试（82个）"),
    ("test_sqlite_storage.py", "SQLite存储测试（46个）"),
    ("test_refactored_modules.py", "重构模块集成测试（36个）"),
]

results = []
total_tests = 0
total_failures = 0
total_errors = 0

for test_file, description in test_files:
    print("-" * 80)
    print(f"运行: {description}")
    print(f"文件: {test_file}")
    print("-" * 80)

    loader = unittest.TestLoader()
    try:
        suite = loader.discover('.', pattern=test_file)
    except Exception as e:
        print(f"错误: 无法加载测试文件 {test_file}: {e}")
        continue

    runner = unittest.TextTestRunner(verbosity=1, stream=sys.stdout)
    result = runner.run(suite)

    results.append({
        'name': description,
        'file': test_file,
        'tests_run': result.testsRun,
        'failures': len(result.failures),
        'errors': len(result.errors),
        'skipped': len(result.skipped),
        'status': 'PASS' if (len(result.failures) == 0 and len(result.errors) == 0) else 'FAIL'
    })

    total_tests += result.testsRun
    total_failures += len(result.failures)
    total_errors += len(result.errors)

    print()
    print(f"  运行测试: {result.testsRun}")
    print(f"  失败: {len(result.failures)}")
    print(f"  错误: {len(result.errors)}")
    print(f"  跳过: {len(result.skipped)}")
    print(f"  状态: {'✅ PASS' if (len(result.failures) == 0 and len(result.errors) == 0) else '❌ FAIL'}")
    print()

print("=" * 80)
print("测试汇总")
print("=" * 80)
print()
print(f"{'测试模块':<40} {'运行':>6} {'失败':>6} {'错误':>6} {'状态':>8}")
print("-" * 80)

for r in results:
    status = '✅ PASS' if r['status'] == 'PASS' else '❌ FAIL'
    print(f"{r['name']:<40} {r['tests_run']:>6} {r['failures']:>6} {r['errors']:>6} {status:>8}")

print("-" * 80)
overall_status = '✅ 全部通过' if (total_failures == 0 and total_errors == 0) else '❌ 存在失败'
print(f"{'总计':<40} {total_tests:>6} {total_failures:>6} {total_errors:>6} {overall_status:>8}")
print()
print("=" * 80)
print(f"结束时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"总测试数: {total_tests}")
print(f"总失败数: {total_failures}")
print(f"总错误数: {total_errors}")
print(f"最终状态: {overall_status}")
print("=" * 80)

sys.exit(0 if (total_failures == 0 and total_errors == 0) else 1)
