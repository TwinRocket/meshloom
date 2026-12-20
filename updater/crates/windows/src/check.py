"""Run by `meshloom-service.exe check`, with the Python of a version nobody uses yet.

Imports what the server cannot start without, down to its compiled files: Windows may refuse
to load one of them. Opens no database and no port, and does not import the app itself.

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
)

if __name__ == "__main__":
    for position, name in enumerate(MODULES):
        try:
            importlib.import_module(name)
        except Exception as error:
            print(f"{name}: {error}", file=sys.stderr)
            sys.exit(100 + position)
