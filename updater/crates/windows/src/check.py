"""Run by `meshloom-service.exe check`, with the Python of a version nobody uses yet.

Imports what the server cannot start without, down to its compiled files: Windows may refuse
to load one of them. A package that does without its compiled files, only slower, is not
listed for them. Opens no database and no port, and does not import the app itself.

Ends with 0, or with 100 plus the position in `MODULES` of the one that failed, with the
reason on the standard error.
"""

import importlib
import sys

MODULES = (
    "ssl",
    "csv",
    "sqlite3",
    "ctypes",
    "asyncio",
    "lzma",
    "zoneinfo",
    "cryptography.hazmat.bindings._rust",
    "nacl.bindings",
    "Crypto.Cipher.AES",
    "Crypto.Protocol.KDF",
    "pydantic_core",
    "rpds",
    "cbor2",
    "watchfiles",
    "uvicorn",
    "fastapi",
    "aiosqlite",
    "websockets",
    "meshcore",
    "aiomqtt",
    "apprise",
    "boto3",
    "pywebpush",
    "webauthn",
    "jsonschema",
    # The Bluetooth radio, which the app loads only when it looks for one.
    "bleak.backends.winrt.client",
    "bleak.backends.winrt.scanner",
    "winrt.windows.foundation.collections",
)

if __name__ == "__main__":
    for position, name in enumerate(MODULES):
        # The tests run this file on other systems too.
        if "winrt" in name and sys.platform != "win32":
            continue
        try:
            importlib.import_module(name)
        except Exception as error:
            print(f"{name}: {error}", file=sys.stderr)
            sys.exit(100 + position)
