import asyncio
import socket

import uvicorn
from smoke import smoke

from app.main import create_app


async def run_smoke(engine):
    # Keep the port reserved so the test cannot hit an existing developer server.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(create_app(engine), log_level="warning", ws="none")
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(15):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Test server stopped before startup")
                    await asyncio.sleep(0.01)
            await smoke(f"http://127.0.0.1:{port}")
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=10)


def test_mcp_over_http(engine):
    asyncio.run(run_smoke(engine))
