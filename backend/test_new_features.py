import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import argparse
from datetime import datetime


def run_temperature_predictor_tests():
    from test_temperature_predictor import TestHoltLinearTrend, TestTemperaturePredictor
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    suite.addTest(loader.loadTestsFromTestCase(TestHoltLinearTrend))
    suite.addTest(loader.loadTestsFromTestCase(TestTemperaturePredictor))
    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


def run_quality_predictor_tests():
    from test_quality_predictor import TestSimplifiedRFRegressor, TestQualityPredictor
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    suite.addTest(loader.loadTestsFromTestCase(TestSimplifiedRFRegressor))
    suite.addTest(loader.loadTestsFromTestCase(TestQualityPredictor))
    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


def run_blowdown_manager_tests():
    from test_blowdown_manager import TestBlowdownRecord, TestBlowdownManagerWithoutRedis, TestBlowdownManagerWithMockRedis
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    suite.addTest(loader.loadTestsFromTestCase(TestBlowdownRecord))
    suite.addTest(loader.loadTestsFromTestCase(TestBlowdownManagerWithoutRedis))
    suite.addTest(loader.loadTestsFromTestCase(TestBlowdownManagerWithMockRedis))
    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


def run_comparison_analyzer_tests():
    from test_comparison_analyzer import TestComparisonAnalyzerKPIs, TestComparisonAnalyzerTrend
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    suite.addTest(loader.loadTestsFromTestCase(TestComparisonAnalyzerKPIs))
    suite.addTest(loader.loadTestsFromTestCase(TestComparisonAnalyzerTrend))
    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


def run_all_tests():
    print("=" * 80)
    print("NEW FEATURES TEST SUITE")
    print("=" * 80)
    print(f"Start time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    all_results = []
    test_categories = [
        ("1. TEMPERATURE PREDICTOR", run_temperature_predictor_tests),
        ("2. QUALITY PREDICTOR", run_quality_predictor_tests),
        ("3. BLOWDOWN MANAGER", run_blowdown_manager_tests),
        ("4. COMPARISON ANALYZER", run_comparison_analyzer_tests),
    ]

    for category_name, test_func in test_categories:
        print("\n" + "=" * 80)
        print(category_name)
        print("=" * 80)
        result = test_func()
        all_results.append((category_name, result))

    print("\n" + "=" * 80)
    print("TEST SUMMARY")
    print("=" * 80)

    total_tests = 0
    total_failures = 0
    total_errors = 0

    for category_name, result in all_results:
        tests_run = result.testsRun
        failures = len(result.failures)
        errors = len(result.errors)
        status = "PASS" if (failures + errors) == 0 else "FAIL"

        print(f"\n{category_name}:")
        print(f"  Tests run: {tests_run}")
        print(f"  Failures:  {failures}")
        print(f"  Errors:    {errors}")
        print(f"  Status:    {status}")

        total_tests += tests_run
        total_failures += failures
        total_errors += errors

    print("\n" + "-" * 80)
    print(f"TOTAL:")
    print(f"  Tests run: {total_tests}")
    print(f"  Failures:  {total_failures}")
    print(f"  Errors:    {total_errors}")

    overall_status = "PASS" if (total_failures + total_errors) == 0 else "FAIL"
    print(f"  Status:    {overall_status}")
    print("\n" + "=" * 80)
    print(f"End time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    return (total_failures + total_errors) == 0


def main():
    parser = argparse.ArgumentParser(description="Run tests for new features")
    parser.add_argument(
        "--module",
        choices=["temperature", "quality", "blowdown", "comparison", "all"],
        default="all",
        help="Which test module to run"
    )
    args = parser.parse_args()

    if args.module == "temperature":
        result = run_temperature_predictor_tests()
        return len(result.failures) + len(result.errors) == 0
    elif args.module == "quality":
        result = run_quality_predictor_tests()
        return len(result.failures) + len(result.errors) == 0
    elif args.module == "blowdown":
        result = run_blowdown_manager_tests()
        return len(result.failures) + len(result.errors) == 0
    elif args.module == "comparison":
        result = run_comparison_analyzer_tests()
        return len(result.failures) + len(result.errors) == 0
    else:
        return run_all_tests()


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
