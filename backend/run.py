"""Start the local API using host and port from backend/.env."""
import uvicorn

from app.config import settings
from app.main import app


if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
