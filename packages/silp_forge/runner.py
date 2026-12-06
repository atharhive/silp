"""Runs inside the sandbox. `call` runs the skill on JSON from stdin; `test` runs test_skill.py.

Standalone on purpose: the sandbox image only has the standard library.
"""

import importlib
import json
import sys
import traceback


def main() -> int:
    mode, pkg = sys.argv[1], sys.argv[2]
    sys.path.insert(0, pkg)
    if mode == "call":
        data = json.load(sys.stdin)
        skill = importlib.import_module("skill")
        print(json.dumps({"result": skill.run(data)}, default=str))
        return 0
    tests = importlib.import_module("test_skill")
    names = sorted(n for n in dir(tests) if n.startswith("test_") and callable(getattr(tests, n)))
    failed = []
    for name in names:
        try:
            getattr(tests, name)()
        except Exception:  # a test failing is the answer, not an error of the runner
            failed.append({"test": name, "error": traceback.format_exc(limit=3)[-600:]})
    print(json.dumps({"total": len(names), "passed": len(names) - len(failed), "failed": failed}))
    return 0 if names and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
