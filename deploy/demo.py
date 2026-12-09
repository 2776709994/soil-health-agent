from __future__ import annotations

import argparse
from contextlib import ExitStack
from ipaddress import IPv4Interface, IPv4Network
import json
import os
import re
from shutil import copy2
import socket
import subprocess
import sys
import time
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

PROJECT = Path(__file__).resolve().parents[1]
HOST = '127.0.0.1'
MCP_PORT = 8100
PRIVATE_NETWORKS = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def port_is_open(port: int, host: str = HOST) -> bool:
    with socket.socket() as client:
        client.settimeout(0.3)
        return client.connect_ex((host, port)) == 0


def lan_interface(value: str) -> IPv4Interface:
    try:
        address = IPv4Interface(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError('请输入本机内网 IPv4 地址及前缀，例如 192.168.1.10/24。') from error
    if not any(address.network.subnet_of(net) for net in PRIVATE_NETWORKS):
        raise argparse.ArgumentTypeError('内网模式只支持本机私有 IPv4 网段。')
    return address


def tunnel_hostname(value: str) -> str:
    hostname = value.lower()
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    if len(hostname) > 253 or not re.fullmatch(rf'(?:{label}\.)+{label}', hostname):
        raise argparse.ArgumentTypeError('请输入隧道绑定的域名，不含协议或端口。')
    return hostname


def prepare_headless_profile(dsh_home: Path, *, reset: bool = False) -> None:
    profile = dsh_home / 'profiles' / 'headless'
    profile.mkdir(parents=True, exist_ok=True)
    manifest = profile / 'package.json'
    if reset or not manifest.exists():
        manifest.write_text(json.dumps({
            'name': 'soil-demo-headless', 'private': True,
            'dsh': {'profile': {'bundles': ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-headless']}},
        }), encoding='utf-8')
    for filename in ('cordis.yml', 'cordis.patch.yml'):
        config = profile / filename
        if reset or not config.exists():
            config.write_text('[]\n', encoding='utf-8')


def prepare_public_workspace(port: int, *, lan: bool = False) -> None:
    mode = 'lan' if lan else 'public'
    runtime = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'SoilAgent' / f'{mode}-{port}'
    workspace = runtime / 'workspace'
    workspace.mkdir(parents=True, exist_ok=True)
    copy2(PROJECT / 'agent-workspace' / 'AGENTS.md', workspace / 'AGENTS.md')
    prepare_headless_profile(runtime / 'dsh', reset=True)
    os.environ['SOIL_PUBLIC_DATA_DIR'] = str(runtime)


def wait_for_mcp(process: subprocess.Popen, port: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'MCP 引擎提前退出，退出码 {process.returncode}。')
        if port_is_open(port):
            return
        time.sleep(0.2)
    raise RuntimeError(f'MCP 引擎未在 {port} 端口就绪。')


def run_workbench(app, hosts: list[str], port: int) -> None:
    if len(hosts) == 1:
        uvicorn.run(app, host=hosts[0], port=port, proxy_headers=False)
        return
    with ExitStack() as stack:
        listeners = []
        for host in hosts:
            listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            if os.name == 'nt':
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((host, port))
            listeners.append(listener)
        uvicorn.Server(uvicorn.Config(app, port=port, proxy_headers=False)).run(sockets=listeners)


def main() -> None:
    parser = argparse.ArgumentParser(description='在本机启动 Agent 工作台和 MCP 引擎。')
    parser.add_argument('--dist', type=Path, default=PROJECT / 'frontend' / 'dist', help='前端构建目录')
    parser.add_argument('--port', type=int, default=8080, help='本机工作台端口')
    parser.add_argument('--mcp-port', type=int, default=MCP_PORT, help='本机 MCP 引擎端口')
    parser.add_argument('--lan-address', type=lan_interface, help='本机内网 IPv4 地址及前缀，例如 192.168.1.10/24')
    parser.add_argument('--tunnel-hostname', type=tunnel_hostname, help='同时支持指定 Cloudflare Tunnel 域名访问演示')
    args = parser.parse_args()
    dist = args.dist.resolve()
    if not (dist / 'index.html').is_file():
        parser.error(f'在 {dist} 找不到 index.html，请先构建前端。')
    if args.tunnel_hostname or args.lan_address:
        runtime_bin = PROJECT / 'deploy' / 'dsh-runtime' / 'node_modules' / '@deepseek-ai' / 'dsh' / 'lib' / 'bin.js'
        if not os.environ.get('DSH_BIN') and not runtime_bin.is_file():
            parser.error('请先安装项目的 Agent 运行器：npm --prefix deploy/dsh-runtime ci --ignore-scripts')
    if not all(1 <= port <= 65535 for port in (args.port, args.mcp_port)) or args.port == args.mcp_port:
        parser.error('网页与 MCP 需使用两个不同的端口，范围为 1–65535。')
    hosts = [str(args.lan_address.ip)] if args.lan_address else []
    if args.tunnel_hostname or not hosts:
        hosts.append(HOST)
    for address, port in [(host, args.port) for host in hosts] + [(HOST, args.mcp_port)]:
        if port_is_open(port, address):
            parser.error(f'{address}:{port} 已在监听，请核实正在运行的服务或更换端口。')

    os.environ['SOIL_MCP_PORT'] = str(args.mcp_port)
    if args.tunnel_hostname or args.lan_address:
        prepare_public_workspace(args.port, lan=bool(args.lan_address and not args.tunnel_hostname))
    else:
        prepare_headless_profile(PROJECT / 'dsh-home')
    from server.main import app

    app.mount('/', StaticFiles(directory=dist, html=True), name='workbench')
    demo_accesses = {}
    if args.lan_address:
        from server.lan_access import LanAccess

        access = LanAccess(args.lan_address, args.port)
        demo_accesses[access.hostname] = access
        print(f'LAN: {access.origin}/', flush=True)
    if args.tunnel_hostname:
        from server.tunnel_access import TunnelAccess

        demo_accesses[args.tunnel_hostname] = TunnelAccess(args.tunnel_hostname)
        print(f'Tunnel: https://{args.tunnel_hostname}/', flush=True)
    if demo_accesses:
        app.state.demo_accesses = demo_accesses
    mcp_environment = {**os.environ, 'SOIL_MCP_HOST': HOST}
    mcp = subprocess.Popen([sys.executable, '-B', '-m', 'engine.mcp_server'], cwd=PROJECT, env=mcp_environment)
    try:
        wait_for_mcp(mcp, args.mcp_port)
        run_workbench(app, hosts, args.port)
    finally:
        if mcp.poll() is None:
            mcp.terminate()
            mcp.wait(timeout=5)


if __name__ == '__main__':
    main()
