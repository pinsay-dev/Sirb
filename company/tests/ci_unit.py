"""CI runner (work 2026-11-22-company-windows): `unittest discover`, verbose, every failure's traceback printed the
moment it happens (a run cut by the time limit still shows them), every thread's stack after LIMIT seconds. Not a
test. Usage: python ci_unit.py [LIMIT] [pattern-or-test-name ...]"""
import faulthandler
import sys
import unittest


class NowResult(unittest.TextTestResult):
    def _now(self, kind, pairs):
        self.stream.writeln("\n----- %s (now): %s\n%s-----" % (kind, pairs[-1][0], pairs[-1][1]))
        self.stream.flush()

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._now("FAIL", self.failures)

    def addError(self, test, err):
        super().addError(test, err)
        self._now("ERROR", self.errors)


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    names = sys.argv[2:]
    faulthandler.dump_traceback_later(limit, exit=True)
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(names) if names else loader.discover(".")
    r = unittest.TextTestRunner(verbosity=2, resultclass=NowResult, stream=sys.stdout).run(suite)
    sys.exit(0 if r.wasSuccessful() else 1)


if __name__ == "__main__":  # multiprocessing children (spawn) import this file again: they must not run the suite
    main()
