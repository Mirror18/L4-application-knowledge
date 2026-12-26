import uvicorn
from app_server.config import settings

def main():
    uvicorn.run(
        "app_server.api.app:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )

if __name__ == "__main__":
    main()
