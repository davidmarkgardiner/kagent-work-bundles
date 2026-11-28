"""Mesh probe for scripts/kro/prove.sh, run inside a probe pod: one plain HTTP GET, printed as one word.

  python -I -c "$(cat mesh_probe.py)" <URL>                ->  http-<status> | reset | timeout | error-<type>
  python -I -c "$(cat mesh_probe.py)" tls-noclient <HOST> <PORT>  ->  refused | served
The second form opens TLS without a client certificate (and, as a negative test only, without checking the server)
and sends one request: a listener that requires a client certificate refuses it.
Standard library only.
"""
import socket
import ssl
import sys
import urllib.error
import urllib.request

if sys.argv[1] == "tls-noclient":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((sys.argv[2], int(sys.argv[3])), timeout=5) as raw:
            with context.wrap_socket(raw) as tls:
                tls.sendall(b"GET / HTTP/1.1\r\nHost: probe\r\n\r\n")
                print("served" if tls.recv(64).startswith(b"HTTP/") else "refused")
    except (OSError, ssl.SSLError):
        print("refused")
    sys.exit(0)

try:
    response = urllib.request.urlopen(sys.argv[1], timeout=5)
    print("http-%d" % response.status)
except urllib.error.HTTPError as error:
    print("http-%d" % error.code)
except (ConnectionResetError, ConnectionRefusedError, ConnectionAbortedError):
    print("reset")
except (socket.timeout, TimeoutError):
    print("timeout")
except urllib.error.URLError as error:
    reason = error.reason
    if isinstance(reason, (ConnectionResetError, ConnectionRefusedError, ConnectionAbortedError)):
        print("reset")
    elif isinstance(reason, (socket.timeout, TimeoutError)):
        print("timeout")
    else:
        print("error-%s" % type(reason).__name__)
except Exception as error:  # http.client.RemoteDisconnected, BadStatusLine: the peer closed without HTTP
    print("reset" if "Remote end closed" in str(error) or type(error).__name__ in ("RemoteDisconnected", "BadStatusLine") else "error-%s" % type(error).__name__)
