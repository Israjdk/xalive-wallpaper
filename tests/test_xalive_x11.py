import os
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("DISPLAY"), "requires an X11 display")
class XPropsErrorHandlerTests(unittest.TestCase):
    def test_handler_survives_temporary_xprops_instances(self):
        script = """
import gc
from xalive_x11 import XProps

temporary = XProps()
del temporary
gc.collect()
props = XProps()
assert props.get(0xFFFFFFFF, "_NET_WM_STATE", "atom") == []
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
