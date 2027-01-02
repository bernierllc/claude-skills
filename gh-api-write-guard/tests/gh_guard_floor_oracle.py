"""1.1.0 on its own, as the oracle for "never allow what the released guard refused"."""
import importlib.util
import os
from unittest import mock

from guardlib import HOOK

_spec = importlib.util.spec_from_file_location("gh_guard_oracle", os.path.join(os.path.dirname(HOOK), "gh_api_write_guard_v110.py"))
_old = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_old)


def refuses(cmd):
    with mock.patch.object(_old, "_used_markers", set()):
        return bool(_old.violations(cmd))
