#!/bin/bash
# Redis port forwarder script for WSL2 Docker
# This script forwards Windows localhost:6380 to WSL Docker Redis

echo "Starting Redis port forwarder..."
echo "WSL IP: 10.72.25.127"
echo "Docker Redis IP: 172.17.0.2"

# Get Docker Redis container IP
DOCKER_REDIS_IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' info-redis 2>/dev/null)
if [ -z "$DOCKER_REDIS_IP" ]; then
    echo "Warning: Could not get Docker Redis IP, using default 172.17.0.2"
    DOCKER_REDIS_IP="172.17.0.2"
fi
echo "Docker Redis IP: $DOCKER_REDIS_IP"

# Kill any existing socat for port 6380
pkill -f "socat.*6380" 2>/dev/null
sleep 1

# Start socat forwarding
echo "Starting socat on 127.0.0.1:6380 -> $DOCKER_REDIS_IP:6379"
socat TCP-LISTEN:6380,bind=127.0.0.1,fork,reuseaddr TCP:$DOCKER_REDIS_IP:6379 &

sleep 2

# Test connection from WSL
echo "Testing connection from WSL..."
timeout 3 bash -c "echo PING | nc 127.0.0.1 6380" 2>/dev/null && echo "WSL test: SUCCESS" || echo "WSL test: FAILED"

echo "Port forwarder started. Press Ctrl+C to stop."
echo "Note: This script needs to be running when using Celery Beat from Windows."

# Keep running
while true; do
    sleep 30
    # Check if socat is still running
    if ! pgrep -f "socat.*6380" > /dev/null; then
        echo "socat died, restarting..."
        socat TCP-LISTEN:6380,bind=127.0.0.1,fork,reuseaddr TCP:$DOCKER_REDIS_IP:6379 &
    fi
done
