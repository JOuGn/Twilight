#!/usr/bin/env python3
"""Localhost-only PostgreSQL bridge from the ECS host to the postgres container."""

from __future__ import annotations

import os
import socket
import socketserver
import sys
import threading

LISTEN_HOST = os.environ.get("TWILIGHT_PG_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("TWILIGHT_PG_LISTEN_PORT", "5432"))
UPSTREAM_HOST = os.environ.get("PG_UPSTREAM_HOST", "").strip()
UPSTREAM_PORT = int(os.environ.get("PG_UPSTREAM_PORT", "5432"))

if not UPSTREAM_HOST:
    print("PG_UPSTREAM_HOST is required", file=sys.stderr)
    raise SystemExit(2)


def pump(source: socket.socket, target: socket.socket) -> None:
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (source, target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Handler(socketserver.StreamRequestHandler):
    upstream_timeout = 5.0

    def handle(self) -> None:
        try:
            upstream = socket.create_connection(
                (UPSTREAM_HOST, UPSTREAM_PORT),
                timeout=self.upstream_timeout,
            )
        except OSError as exc:
            print(f"postgres bridge upstream failed: {exc}", file=sys.stderr)
            return

        try:
            pump_threads = [
                threading.Thread(target=pump, args=(self.connection, upstream)),
                threading.Thread(target=pump, args=(upstream, self.connection)),
            ]
            for thread in pump_threads:
                thread.start()
            pump_threads[0].join()
            pump_threads[1].join()
        finally:
            upstream.close()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


with Server((LISTEN_HOST, LISTEN_PORT), Handler) as server:
    server.serve_forever()
