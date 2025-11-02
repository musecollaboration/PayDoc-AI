"""Test runner script for PayDoc AI."""

import os
import sys
import subprocess
from pathlib import Path


def run_tests():
    """Run the complete test suite."""
    project_root = Path(__file__).parent
    os.chdir(project_root)

    print("🧪 Running PayDoc AI Test Suite")
    print("=" * 50)

    # Test commands to run
    test_commands = [
        {
            "name": "Unit Tests",
            "cmd": ["python", "-m", "pytest", "tests/unit/", "-v", "--tb=short"],
            "description": "Running unit tests for core components"
        },
        {
            "name": "Integration Tests",
            "cmd": ["python", "-m", "pytest", "tests/integration/", "-v", "--tb=short"],
            "description": "Running integration tests for full pipeline"
        },
        {
            "name": "Coverage Report",
            "cmd": ["python", "-m", "pytest", "--cov=app", "--cov-report=term-missing", "tests/"],
            "description": "Generating coverage report"
        },
        {
            "name": "Type Checking",
            "cmd": ["python", "-m", "mypy", "app/"],
            "description": "Running static type checking"
        },
        {
            "name": "Code Quality",
            "cmd": ["python", "-m", "ruff", "check", "app/", "tests/"],
            "description": "Running code quality checks"
        }
    ]

    results = {}

    for test in test_commands:
        print(f"\n📋 {test['name']}")
        print(f"   {test['description']}")
        print("-" * 30)

        try:
            result = subprocess.run(
                test['cmd'],
                capture_output=True,
                text=True,
                check=False
            )

            if result.returncode == 0:
                print(f"✅ {test['name']} PASSED")
                results[test['name']] = "PASSED"
            else:
                print(f"❌ {test['name']} FAILED")
                print(f"Error output: {result.stderr}")
                results[test['name']] = "FAILED"

        except Exception as e:
            print(f"💥 {test['name']} ERROR: {e}")
            results[test['name']] = "ERROR"

    # Summary
    print("\n" + "=" * 50)
    print("📊 TEST SUMMARY")
    print("=" * 50)

    passed = sum(1 for status in results.values() if status == "PASSED")
    failed = sum(1 for status in results.values() if status == "FAILED")
    errors = sum(1 for status in results.values() if status == "ERROR")

    for test_name, status in results.items():
        emoji = "✅" if status == "PASSED" else "❌" if status == "FAILED" else "💥"
        print(f"{emoji} {test_name}: {status}")

    print(f"\nTotal: {len(results)} | Passed: {passed} | Failed: {failed} | Errors: {errors}")

    if failed == 0 and errors == 0:
        print("\n🎉 All tests passed! Production ready! 🚀")
        return 0
    else:
        print(f"\n⚠️  Some tests failed. Please review and fix issues.")
        return 1


def run_quick_tests():
    """Run only fast unit tests."""
    print("⚡ Running Quick Unit Tests")
    print("=" * 30)

    result = subprocess.run([
        "python", "-m", "pytest",
        "tests/unit/",
        "-m", "not slow",
        "-v", "--tb=short"
    ], check=False)

    return result.returncode


def run_coverage():
    """Generate detailed coverage report."""
    print("📈 Generating Coverage Report")
    print("=" * 30)

    result = subprocess.run([
        "python", "-m", "pytest",
        "--cov=app",
        "--cov-report=html:htmlcov",
        "--cov-report=term-missing",
        "--cov-report=xml",
        "tests/"
    ], check=False)

    if result.returncode == 0:
        print("\n📊 Coverage report generated:")
        print("   - HTML report: htmlcov/index.html")
        print("   - XML report: coverage.xml")

    return result.returncode


def run_integration_only():
    """Run only integration tests."""
    print("🔗 Running Integration Tests Only")
    print("=" * 35)

    result = subprocess.run([
        "python", "-m", "pytest",
        "tests/integration/",
        "-v", "--tb=short"
    ], check=False)

    return result.returncode


def main():
    """Main test runner function."""
    if len(sys.argv) < 2:
        print("Usage: python run_tests.py [all|quick|coverage|integration]")
        print("\nOptions:")
        print("  all         - Run complete test suite with quality checks")
        print("  quick       - Run only fast unit tests")
        print("  coverage    - Generate detailed coverage report")
        print("  integration - Run only integration tests")
        return 1

    command = sys.argv[1].lower()

    if command == "all":
        return run_tests()
    elif command == "quick":
        return run_quick_tests()
    elif command == "coverage":
        return run_coverage()
    elif command == "integration":
        return run_integration_only()
    else:
        print(f"Unknown command: {command}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
