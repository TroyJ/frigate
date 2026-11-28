"""No SQLite connection in Frigate may ask for more than 32 MB of page cache.

SQLite's page cache is per connection and never shrinks. Upstream asks for
512 MB in three places (the main process, the recording process and the
embeddings process); on a small machine each connection then grows toward
that figure as recordings are browsed. The fork uses 32 MB everywhere. This
test reads the source, so a rebase onto upstream that brings 512 MB back in
any file fails here.
"""

import ast
import unittest
from pathlib import Path

MAX_CACHE_KIB = 32 * 1000
FRIGATE_DIR = Path(__file__).resolve().parent.parent


def _number(node: ast.AST) -> float:
    """The value of a literal arithmetic expression such as -32 * 1000."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_number(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _number(node.left) * _number(node.right)
    raise ValueError(f"not a literal number: {ast.dump(node)}")


def cache_sizes() -> list[tuple[str, int, float]]:
    """Every "cache_size" pragma in frigate/: (file, line, value)."""
    found = []
    for path in sorted(FRIGATE_DIR.rglob("*.py")):
        if "test" in path.parts:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "cache_size":
                    found.append(
                        (
                            str(path.relative_to(FRIGATE_DIR)),
                            value.lineno,
                            _number(value),
                        )
                    )
    return found


class TestDatabaseCacheSize(unittest.TestCase):
    def test_every_connection_asks_for_at_most_32_mb(self):
        sizes = cache_sizes()
        files = {f for f, _, _ in sizes}
        for expected in ("app.py", "record/record.py", "embeddings/maintainer.py"):
            self.assertIn(expected, files, f"no cache_size pragma found in {expected}")

        for file, line, value in sizes:
            # negative means "this many KiB"; positive would mean pages
            self.assertLess(value, 0, f"{file}:{line}: cache_size must be given in KiB")
            self.assertLessEqual(
                -value,
                MAX_CACHE_KIB,
                f"{file}:{line}: cache_size asks for {-value / 1000:.0f} MB, "
                f"more than {MAX_CACHE_KIB / 1000:.0f} MB per connection",
            )


if __name__ == "__main__":
    unittest.main()
