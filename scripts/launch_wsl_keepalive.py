"""
Detached WSL2 keep-alive launcher.
Spawns a hidden wsl.exe running an infinite sleep loop so WSL2 does not
auto-shutdown (which would tear down the 6380->6379 port forwarding
that celery/backend rely on). Detached so it survives job cleanup.
"""
import subprocess

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

proc = subprocess.Popen(
    ["wsl.exe", "-d", "Ubuntu", "--", "bash", "-c",
     "while true; do sleep 300; done"],
    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)

print(f"WSL_KEEPALIVE_PID={proc.pid}")
