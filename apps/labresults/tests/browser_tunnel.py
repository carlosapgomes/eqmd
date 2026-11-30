"""Loopback TCP tunnel helper run inside eqmd_dev (verification.md).

Reads ``LAB_BROWSER_TARGET_HOST``/``LAB_BROWSER_TARGET_PORT`` from the
environment (fixed by the driver handshake, never by the browser) and
forwards stdin/stdout byte streams to that single loopback target.
"""

import os
import socket
import threading


def _pump(source, write):
    try:
        while True:
            chunk = (
                source.recv(65536)
                if hasattr(source, "recv")
                else os.read(source, 65536)
            )
            if not chunk:
                break
            write(chunk)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    finally:
        try:
            if hasattr(write, "__self__"):
                write.__self__.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def main() -> None:
    host = os.environ.get("LAB_BROWSER_TARGET_HOST", "127.0.0.1")
    port = int(os.environ.get("LAB_BROWSER_TARGET_PORT", "0"))
    if host != "127.0.0.1" or port <= 0:
        raise SystemExit("tunnel target must be loopback with a fixed port")
    sock = socket.create_connection((host, port))

    def write_stdout(chunk):
        view = memoryview(chunk)
        while view:
            written = os.write(1, view)
            view = view[written:]

    stdin_thread = threading.Thread(target=_pump, args=(0, sock.sendall), daemon=True)
    stdin_thread.start()
    _pump(sock, write_stdout)


if __name__ == "__main__":
    main()
