"""List only named Conda runtime DLLs; PyInstaller resolves their dependencies."""
import sys
from pathlib import Path

RUNTIME_NAMES = (
    'python3.dll', 'libssl-*.dll', 'libcrypto-*.dll', 'ffi-*.dll', 'libffi-*.dll',
    'vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll',
    'msvcp140_1.dll', 'msvcp140_2.dll',
)

def runtime_dlls(prefix):
    prefix = Path(prefix).resolve()
    library = prefix / 'Library' / 'bin'
    if not library.is_dir():
        return []
    found = {}
    for directory in (prefix, library):
        for name in RUNTIME_NAMES:
            for path in sorted(directory.glob(name)):
                if path.is_file():
                    found.setdefault(path.name.lower(), path.resolve())
    return sorted(found.values())

if __name__ == '__main__':
    for path in runtime_dlls(sys.prefix):
        print(path)
