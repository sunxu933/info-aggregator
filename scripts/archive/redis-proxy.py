"""
Redis proxy server for Windows to WSL2 Docker.

This script creates a local TCP proxy that forwards connections
to the Redis server running in WSL2 Docker.

Run this script before starting Celery Beat.
"""
import socket
import threading
import signal
import sys

LOCAL_HOST = '127.0.0.1'
LOCAL_PORT = 6380
REMOTE_HOST = '172.17.0.2'  # Docker Redis IP
REMOTE_PORT = 6379

def handle_client(client_socket, client_addr):
    """Handle a single client connection by proxying to Redis."""
    try:
        # Connect to remote Redis
        remote_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        remote_socket.settimeout(10)
        remote_socket.connect((REMOTE_HOST, REMOTE_PORT))
        print(f"[PROXY] Client {client_addr} connected to Redis")

        # Bidirectional forwarding
        def forward(src, dst, direction):
            try:
                while True:
                    data = src.recv(4096)
                    if not data:
                        break
                    dst.sendall(data)
                    if direction == "client->redis":
                        print(f"[PROXY] Forwarded {len(data)} bytes client->redis")
                    else:
                        print(f"[PROXY] Forwarded {len(data)} bytes redis->client")
            except Exception as e:
                print(f"[PROXY] Forward error ({direction}): {e}")
            finally:
                try:
                    src.close()
                except:
                    pass
                try:
                    dst.close()
                except:
                    pass

        # Start bidirectional forwarding
        t1 = threading.Thread(target=forward, args=(client_socket, remote_socket, "client->redis"))
        t2 = threading.Thread(target=forward, args=(remote_socket, client_socket, "redis->client"))
        t1.daemon = True
        t2.daemon = True
        t1.start()
        t2.start()

    except Exception as e:
        print(f"[PROXY] Error handling client {client_addr}: {e}")
        client_socket.close()

def main():
    print(f"[PROXY] Starting Redis proxy: {LOCAL_HOST}:{LOCAL_PORT} -> {REMOTE_HOST}:{REMOTE_PORT}")

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    try:
        server.bind((LOCAL_HOST, LOCAL_PORT))
        server.listen(5)
        print(f"[PROXY] Proxy listening on {LOCAL_HOST}:{LOCAL_PORT}")

        # Handle shutdown gracefully
        def signal_handler(sig, frame):
            print("\n[PROXY] Shutting down...")
            server.close()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        while True:
            client_socket, client_addr = server.accept()
            thread = threading.Thread(target=handle_client, args=(client_socket, client_addr))
            thread.daemon = True
            thread.start()

    except Exception as e:
        print(f"[PROXY] Server error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
