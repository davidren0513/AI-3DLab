#!/usr/bin/env python3
"""One service process, loopback + explicit private Tailscale listeners.

Direct sockets preserve WebSockets/camera streaming. Never binds 0.0.0.0.
"""
import argparse
import ipaddress
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
import uvicorn

ROOT = Path(__file__).resolve().parent.parent


def listening_socket(host, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Windows REUSEADDR permits concurrent listeners and ambiguous routing.
        option = socket.SO_EXCLUSIVEADDRUSE if sys.platform == 'win32' else socket.SO_REUSEADDR
        sock.setsockopt(socket.SOL_SOCKET, option, 1)
        sock.bind((host, port))
        sock.listen(2048)
        return sock
    except OSError:
        sock.close()
        raise


def main():
    p = argparse.ArgumentParser()
    p.add_argument('service', choices=['studio', 'bambuddy'])
    p.add_argument('--port', type=int, help='Override the default service port')
    p.add_argument('--host', help='Explicit bind host (e.g. 0.0.0.0 for LAN Docker); defaults to 127.0.0.1')
    args = p.parse_args()
    port = args.port if args.port is not None else (8018 if args.service == 'studio' else 8017)
    if not 1 <= port <= 65535:
        p.error('port must be between 1 and 65535')
    if args.service == 'studio':
        os.environ['PRINTLAB_STUDIO_PORT'] = str(port)
    module = 'printlab.api:app' if args.service == 'studio' else 'backend.app.main:app'
    sys.path.insert(0, str(ROOT / ('Harness' if args.service == 'studio' else 'Runtime/vendor/bambuddy')))
    explicit_host = (args.host or (os.environ.get('PRINTLAB_STUDIO_HOST') if args.service == 'studio' else '') or '').strip()
    hosts = [explicit_host] if explicit_host else ['127.0.0.1']
    if not explicit_host:
        try:
            # macOS app CLI can be unavailable to launchd even while Tailscale is online.
            # The installer records the observed address; it is not a public bind.
            cfg = json.loads((ROOT/'Runtime/config.json').read_text(encoding="utf-8"))
            ip = cfg.get('tailscale_ip')
            if not ip:
                raise ValueError('No remote listener configured')
            if ipaddress.ip_address(ip) in ipaddress.ip_network('100.64.0.0/10'):
                hosts.append(ip)
        except (OSError, ValueError, subprocess.SubprocessError):
            print('Listening on localhost only.',flush=True)
    else:
        print(f'Listening on {explicit_host}:{port}.', flush=True)
    proxy_headers = os.environ.get('PRINTLAB_PROXY_HEADERS', '').strip().lower() in {'1', 'true', 'yes'}
    sockets=[]
    try:
        for host in hosts:
            try:
                sockets.append(listening_socket(host, port))
            except OSError as error:
                if host == hosts[0]:
                    p.exit(1, f'Cannot listen on {host}:{port}: {error}. '
                           'Check the existing service before starting another workbench; '
                           'use --port for a separate workspace.\n')
                print('Private Tailscale address not available; restart when network returns.',flush=True)
        config=uvicorn.Config(module,loop='asyncio',host=hosts[0],port=port,proxy_headers=proxy_headers)
        uvicorn.Server(config).run(sockets=sockets)
    finally:
        for sock in sockets:sock.close()


if __name__=='__main__':
    main()
