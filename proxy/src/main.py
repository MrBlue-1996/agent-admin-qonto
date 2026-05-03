import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.routes.clients import router as clients_router
from src.routes.health import router as health_router
from src.routes.invoices import router as invoices_router
from src.routes.products import router as products_router
from src.routes.quotes import router as quotes_router
from src.ws_client import ws_connect


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(ws_connect())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Qonto API Proxy",
    description="Per-client Railway proxy that holds Qonto credentials and forwards requests.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(quotes_router)
app.include_router(invoices_router)
app.include_router(clients_router)
app.include_router(products_router)
