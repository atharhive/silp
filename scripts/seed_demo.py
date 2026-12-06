"""Load the demo project. Same as `python -m silp_services seed-demo` (see docs/demo-script.md)."""

import runpy
import sys

if __name__ == "__main__":
    sys.argv = ["silp_services", "seed-demo", *sys.argv[1:]]
    runpy.run_module("silp_services", run_name="__main__")
