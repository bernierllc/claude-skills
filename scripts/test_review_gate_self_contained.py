"""review-gate is vendored alone, so its tests must not load files from another skill.

Static check of string literals: a path into a sibling skill ("<skill>/..."), a sibling used as a `/` path
operand, or a hyphenated sibling name on its own. A path assembled some other way is not seen.
"""
import ast
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIBLINGS = {p.relative_to(ROOT).parts[0] for p in ROOT.glob("*/**/SKILL.md")} - {"review-gate"}

# References that predate this check; each tolerates the sibling being absent. Do not add to this list:
# move the test to the skill it needs, or here to scripts/.
KNOWN = {
    ("test_check_review_gate.py", "adversarial-review"): 1,
    ("test_doctor_gate_producer.py", "nevar-security-review"): 1,
    ("test_forged_gate.py", "pr-merge-flow"): 1,
    ("test_install_workflow.py", "nevar-security-review"): 1,
    ("test_security_lane.py", "adversarial-review"): 1,
    ("test_security_lane.py", "nevar-security-review"): 2,
}


def sibling_refs(source):
    """The sibling skill named by each path-like string literal in source."""
    nodes = list(ast.walk(ast.parse(source)))
    operands = {id(side) for n in nodes if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
                for side in (n.left, n.right)}
    found = []
    for n in nodes:
        if not (isinstance(n, ast.Constant) and isinstance(n.value, str)):
            continue
        parts = n.value.split("/")
        while parts[0] in (".", ".."):
            parts = parts[1:] or [""]
        if parts[0] in SIBLINGS and (len(parts) > 1 or id(n) in operands or "-" in parts[0]):
            found.append(parts[0])
    return found


class ReviewGateSelfContained(unittest.TestCase):
    def test_no_new_sibling_reference(self):
        found = Counter((path.name, name) for path in (ROOT / "review-gate" / "tests").rglob("*.py")
                        for name in sibling_refs(path.read_text(encoding="utf-8")))
        self.assertEqual(dict(found), KNOWN, "a vendored review-gate has no sibling skills beside it")

    def test_old_rate_limit_retry_shape_is_caught(self):
        old = 'guard = load("guard", "pr-merge-flow/scripts/pr-guard.py")\n'
        self.assertEqual(sibling_refs(old), ["pr-merge-flow"])

    def test_path_operand_and_relative_forms_are_caught(self):
        self.assertEqual(sibling_refs('p = ROOT / "commit" / "SKILL.md"\n'), ["commit"])
        self.assertEqual(sibling_refs('p = "../pr-merge-flow/scripts"\n'), ["pr-merge-flow"])
        self.assertEqual(sibling_refs('kind = "commit"\np = "scripts/x.py"\n'), [])


if __name__ == "__main__":
    unittest.main()
