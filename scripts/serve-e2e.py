"""Give the browser suite a live listener that belongs to its isolated server."""

import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def serve():
    from backend.desktop_launcher import _reserve_port_socket, _write_json_atomic

    host = "127.0.0.1"
    folder = Path(os.environ["TOUHOU_DATA_DIR"])
    if os.environ.get("TOUHOU_E2E_MOCK_AI") != "1" or not folder.is_dir():
        raise RuntimeError("Start this server through scripts/run-e2e.mjs")
    port, listener = _reserve_port_socket(host, 0)
    with listener:
        os.environ.update(APP_HOST=host, APP_PORT=str(port))
        config = uvicorn.Config("backend.api:app", host=host, port=port, log_level="warning")
        _write_json_atomic(folder / "listener.json", {"port": port, "run": os.environ["TOUHOU_E2E_RUN"]})
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    serve()
