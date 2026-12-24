"""Run the named test modules and fail unless every test in them runs and passes."""

import sys
import unittest


def main():
    names = sys.argv[1:]
    suites = [unittest.defaultTestLoader.loadTestsFromName(name) for name in names]
    problems = [
        f"No tests found: {name}"
        for name, suite in zip(names, suites)
        if not suite.countTestCases()
    ]
    runner = unittest.TextTestRunner(verbosity=2, warnings="default")
    result = runner.run(unittest.TestSuite(suites))
    for test, reason in result.skipped:
        problems.append(f"Required test was skipped: {test.id()}: {reason}")
    for test, _ in result.expectedFailures:
        problems.append(f"Required test is an expected failure: {test.id()}")
    for problem in problems:
        print(problem, file=sys.stderr)
    return int(not names or bool(problems) or not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
