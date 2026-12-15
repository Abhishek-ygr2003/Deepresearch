import sys
from pathlib import Path

# src-layout: make `import dr` work without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from fixtures.model_server import FakeModelServer  # noqa: E402


@pytest.fixture
def model_server():
    server = FakeModelServer()
    server.start()
    try:
        yield server
    finally:
        server.close()
