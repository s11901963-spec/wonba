import re
import unittest
from pathlib import Path

M = Path(__file__).resolve().parents[1] / "server" / "migrations"


class MigrationShapeTests(unittest.TestCase):
    def test_no_statement_has_a_long_compound_select(self):
        # the Durable Object's SQLite answers "too many terms in compound SELECT" (a 500 on every request) past a few terms
        for f in sorted(M.glob("*.sql")):
            text = "\n".join(re.sub(r"--.*$", "", ln) for ln in f.read_text(encoding="utf-8").split("\n"))
            for stmt in re.split(r";\s*(?:\n|$)", text):
                self.assertLessEqual(len(re.findall(r"\bUNION\b", stmt)), 6, f"{f.name}: {stmt[:80]!r}")


if __name__ == "__main__":
    unittest.main()
