import unittest
import sys
from datetime import datetime

print("=" * 80)
print("快速验证 - 所有单元测试（跳过gRPC集成测试）")
print("=" * 80)
print(f"开始时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print("=" * 80)
print()

loader = unittest.TestLoader()

suite = unittest.TestSuite()

suite.addTests(loader.discover('.', pattern='test_new_features.py'))
suite.addTests(loader.discover('.', pattern='test_sqlite_storage.py'))

inference_suite = loader.discover('.', pattern='test_inference_service.py')
for test_group in inference_suite:
    for test in test_group:
        if 'TestInferenceIntegration' not in str(test):
            suite.addTest(test)

refactored_suite = loader.discover('.', pattern='test_refactored_modules.py')
for test_group in refactored_suite:
    for test in test_group:
        if 'TestMainAPI' not in str(test):
            suite.addTest(test)

runner = unittest.TextTestRunner(verbosity=1, stream=sys.stdout)
result = runner.run(suite)

print()
print("=" * 80)
print("快速验证结果")
print("=" * 80)
print(f"总测试数: {result.testsRun}")
print(f"失败数: {len(result.failures)}")
print(f"错误数: {len(result.errors)}")
print(f"跳过数: {len(result.skipped)}")
print(f"状态: {'✅ 全部通过' if (len(result.failures) == 0 and len(result.errors) == 0) else '❌ 存在失败'}")
print("=" * 80)

sys.exit(0 if (len(result.failures) == 0 and len(result.errors) == 0) else 1)
