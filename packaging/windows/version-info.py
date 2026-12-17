# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Write build/version-info.txt (the .exe's Properties → Details) from caracal/__init__.py."""
import os
import re

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(os.path.dirname(here))
with open(os.path.join(root, "caracal", "__init__.py"), encoding="utf-8") as fh:
    v = re.search(r'__version__ = "(\d+)\.(\d+)"', fh.read())
major, minor = int(v.group(1)), int(v.group(2))
text = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=(%(a)d, %(b)d, 0, 0), prodvers=(%(a)d, %(b)d, 0, 0),
                    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Spazcat Enterprises'),
      StringStruct('FileDescription', 'Caracal'),
      StringStruct('FileVersion', '%(a)d.%(b)d'),
      StringStruct('InternalName', 'Caracal'),
      StringStruct('LegalCopyright', 'Copyright 2026 Spazcat Enterprises. Apache License 2.0'),
      StringStruct('OriginalFilename', 'Caracal.exe'),
      StringStruct('ProductName', 'Caracal for Windows'),
      StringStruct('ProductVersion', '%(a)d.%(b)d')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""" % {"a": major, "b": minor}
os.makedirs(os.path.join(root, "build"), exist_ok=True)
with open(os.path.join(root, "build", "version-info.txt"), "w", encoding="utf-8") as fh:
    fh.write(text)
print("%d.%d" % (major, minor))
