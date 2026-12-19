"""The Postgres named by DATABASE_URL is reachable (in CI: the service container)."""

import os
import socket
import struct
from urllib.parse import urlsplit

import pytest

# Postgres wire protocol: an SSLRequest packet is answered with one byte, "S" or "N".
SSL_REQUEST = struct.pack("!ii", 8, 80877103)


def test_postgres_answers() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is not set")
    url = urlsplit(database_url)
    address = (url.hostname or "localhost", url.port or 5432)
    with socket.create_connection(address, timeout=5) as conn:
        conn.sendall(SSL_REQUEST)
        assert conn.recv(1) in (b"S", b"N")
