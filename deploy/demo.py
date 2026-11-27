from __future__ import annotations

import argparse
import os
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


def port_is_open(port: int) -> bool:
    with socket.socket() as client:
        client.settimeout(0.3)
        return client.connect_ex((HOST, port)) == 0


def wait_for_mcp(process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'MCP 引擎提前退出，退出码 {process.returncode}。')
        if port_is_open(MCP_PORT):
            return
        time.sleep(0.2)
    raise RuntimeError(f'MCP 引擎未在 {MCP_PORT} 端口就绪。')


def main() -> None:
    parser = argparse.ArgumentParser(description='在本机启动 Agent 工作台和 MCP 引擎。')
    parser.add_argument('--dist', type=Path, default=PROJECT / 'frontend' / 'dist', help='前端构建目录')
    parser.add_argument('--port', type=int, default=8080, help='本机工作台端口')
    args = parser.parse_args()
    dist = args.dist.resolve()
    if not (dist / 'index.html').is_file():
        parser.error(f'在 {dist} 找不到 index.html，请先构建前端。')
    if not 1 <= args.port <= 65535 or args.port == MCP_PORT:
        parser.error(f'端口须在 1–65535 之间，并避开 MCP 端口 {MCP_PORT}。')
    for port in (args.port, MCP_PORT):
        if port_is_open(port):
            parser.error(f'端口 {port} 已在监听，请核实正在运行的服务。')

    from server.main import app

    app.mount('/', StaticFiles(directory=dist, html=True), name='workbench')
    mcp_environment = {**os.environ, 'SOIL_MCP_HOST': HOST, 'SOIL_MCP_PORT': str(MCP_PORT)}
    mcp = subprocess.Popen([sys.executable, '-B', '-m', 'engine.mcp_server'], cwd=PROJECT, env=mcp_environment)
    try:
        wait_for_mcp(mcp)
        uvicorn.run(app, host=HOST, port=args.port)
    finally:
        if mcp.poll() is None:
            mcp.terminate()
            mcp.wait(timeout=5)


if __name__ == '__main__':
    main()
