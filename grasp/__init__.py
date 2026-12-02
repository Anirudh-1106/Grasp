"""Grasp: learning integrity and retention intelligence.

The package is organised around one loop: Detect -> Diagnose -> Decide -> Deliver -> Prove.
"""

import os as _os

# joblib otherwise shells out to count physical cores on Windows and prints a traceback.
_os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(_os.cpu_count() or 1))

__version__ = "0.1.0"
