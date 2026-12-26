import argparse
import sys
import uvicorn
from app_server.config import settings

def main():
    parser = argparse.ArgumentParser(description="AICoding L4 Application Server")
    subparsers = parser.add_subparsers(dest="command")

    serve_parser = subparsers.add_parser("serve", help="Run HTTP server")
    serve_parser.add_argument("--host", default=settings.host, help="Bind host")
    serve_parser.add_argument("--port", type=int, default=settings.port, help="Bind port")

    args = parser.parse_args()

    if args.command == "serve" or args.command is None:
        host = getattr(args, "host", settings.host)
        port = getattr(args, "port", settings.port)
        print(f"Starting L4 server on http://{host}:{port} ...")
        uvicorn.run("app_server.api.app:app", host=host, port=port, reload=False)
    else:
        parser.print_help()
        sys.exit(1)

if __name__ == "__main__":
    main()
