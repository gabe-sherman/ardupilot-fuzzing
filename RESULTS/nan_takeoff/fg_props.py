# Read or set FlightGear properties over its telnet props server (fgfs --telnet=5401).
#   fg_props.py get <path>...
#   fg_props.py set <path> <value> [<path> <value>...]
import socket, sys, time

cmd, args = sys.argv[1], sys.argv[2:]
s = socket.create_connection(('127.0.0.1', 5401), timeout=10)
if cmd == 'get':
    for p in args:
        s.sendall(f'get {p}\r\n'.encode()); time.sleep(0.3)
        print(s.recv(4096).decode(errors='replace').strip().splitlines()[0])
elif cmd == 'set':
    assert len(args) % 2 == 0, 'set takes <path> <value> pairs'
    for path, val in zip(args[::2], args[1::2]):
        s.sendall(f'set {path} {val}\r\n'.encode())
else:
    sys.exit('usage: fg_props.py get|set ...')
s.sendall(b'quit\r\n'); s.close()
