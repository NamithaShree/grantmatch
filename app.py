"""Entrypoint to launch the GrantMatch MVP web application."""

import os
from backend.server import run_server

if __name__ == "__main__":
    host = os.environ.get("GRANTMATCH_HOST", "127.0.0.1")
    port = int(os.environ.get("GRANTMATCH_PORT", "8090"))
    run_server(host=host, port=port)

