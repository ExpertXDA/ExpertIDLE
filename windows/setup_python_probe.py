"""Isolated, bounded stdout for the native installer's read-only Python probe."""
import json
import struct
import sys
import sysconfig
print(json.dumps({'ok': (sys.implementation.name == 'cpython' and
                        (3, 11) <= sys.version_info[:2] <= (3, 15) and
                        struct.calcsize('P') == 8 and not sysconfig.get_config_var('Py_GIL_DISABLED')),
                  'version': sys.version.split()[0], 'executable': sys.executable}))
