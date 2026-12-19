"""Single-owner dispatch to two trusted loopback receipt endpoints."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from math import isfinite
from pathlib import Path
import socket
import sqlite3
from time import monotonic

from manifest_worker import poll_corrections


def send_receipt(port, row, timeout):
    """One newline-delimited JSON request per connection, with one total deadline."""
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("Expected a finite positive receiver deadline")
    end = monotonic() + timeout

    def remaining():
        seconds = end - monotonic()
        if seconds <= 0:
            raise TimeoutError("Receiver deadline expired")
        return seconds

    payload = json.dumps(row, separators=(",", ":")).encode() + b"\n"
    try:
        with socket.socket() as client:
            client.settimeout(remaining())
            client.connect(("127.0.0.1", port))
            client.settimeout(remaining())
            client.sendall(payload)
            reply = b""
            while len(reply) < 3:
                client.settimeout(remaining())
                chunk = client.recv(3 - len(reply))
                if not chunk:
                    raise ConnectionError("Receiver closed before acknowledgment")
                reply += chunk
            remaining()
            if reply != b"OK\n":
                raise ValueError("Receiver rejected correction")
    except TimeoutError as error:
        raise ConnectionError("Receiver deadline expired") from error


def poll_loopback(directory, ports, tick, timeout, batch=16):
    """Use independent connections to the initialized worker database and each desk."""
    desks = ("risk-desk", "monitoring-desk")
    if set(ports) != set(desks):
        raise ValueError("Expected both desk endpoints")

    def poll(desk):
        def deliver(row):
            send_receipt(ports[desk], row, timeout)
        with closing(sqlite3.connect(Path(directory) / "worker.db")) as db:
            return poll_corrections(db, deliver, tick, batch, desks=(desk,))[desk]

    with ThreadPoolExecutor(max_workers=len(desks)) as pool:
        return dict(zip(desks, pool.map(poll, desks)))
