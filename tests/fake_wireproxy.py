"""Stand-in for wireproxy in the smoke test: listens on a port, or fails.

  python fake_wireproxy.py 25399     accepts connections until it is stopped
  python fake_wireproxy.py fail      prints an error and exits with code 1
"""
import socket
import sys

if sys.argv[1] == "fail":
    sys.exit("bad configuration")
server = socket.create_server(("127.0.0.1", int(sys.argv[1])))
print("listening", flush=True)
while True:
    server.accept()[0].close()
