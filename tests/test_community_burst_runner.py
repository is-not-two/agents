"""Exercise the runner's real terminal verdict AST without network or model calls."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace


def verdict_exit(source: str, outcomes: list[bool], repeat: int) -> int:
    """Execute only the actual final verdict, never the runner's setup/load work."""
    last=ast.parse(source).body[-1]
    if not isinstance(last,ast.If):return 0
    assert any(isinstance(n,ast.Name) and n.id=='outcomes' for n in ast.walk(last))
    program=ast.fix_missing_locations(ast.Module(body=[last],type_ignores=[]))
    try:exec(compile(program,'actual-runner-verdict','exec'),{'outcomes':outcomes,'options':SimpleNamespace(repeat=repeat)})  # noqa: S102
    except SystemExit as exc:return exc.code
    return 0


class FixedBurstVerdict(unittest.TestCase):
    def test_failed_or_incomplete_fixed_trials_cannot_exit_zero(self):
        source=(Path(__file__).resolve().parents[1]/'output/community-vue/identity-diagnostics-run.py').read_text(encoding='utf-8')
        for results,repeat,code in [([False,True],2,1),([True,False],2,1),([True],2,1),([],2,1),([True,True],2,0)]:
            with self.subTest(results=results):self.assertEqual(verdict_exit(source,results,repeat),code)


if __name__=='__main__':unittest.main()
