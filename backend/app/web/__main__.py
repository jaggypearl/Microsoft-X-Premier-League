"""Start the website: python -m app.web [--port 8000] [--open]"""

import argparse
import sys
import webbrowser

from app.web.server import make_server


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.web", description="Inside the Game: the match website, on this computer only.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open", action="store_true", help="Open the website in the default browser.")
    args = parser.parse_args()
    try:
        server = make_server(args.port)
    except OSError as error:
        print(f"Port {args.port} is not available ({error}). Try --port 8001.", file=sys.stderr)
        return 1
    address = f"http://127.0.0.1:{args.port}"
    print(f"Inside the Game is running at {address}  (Ctrl+C to stop)", file=sys.stderr)
    if args.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
