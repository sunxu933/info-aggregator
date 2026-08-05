"""
启动 Celery Beat 调度器。

使用方式:
    python run_celery_beat.py

确保 .env 文件位于 backend/ 目录。
"""
import os
import sys
import subprocess
import signal
import time
import logging

# 设置工作目录
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# 加载 .env 文件
from dotenv import load_dotenv
load_dotenv('.env')

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('../logs/celery_beat.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def main():
    logger.info("=" * 60)
    logger.info("Starting Celery Beat Scheduler")
    logger.info("Working directory: %s", os.getcwd())
    logger.info("Redis Broker: %s", os.getenv('CELERY_BROKER_URL'))
    logger.info("=" * 60)

    # 启动 Celery Beat
    cmd = [
        sys.executable,
        '-m', 'celery',
        '-A', 'app.tasks.celery_app:celery_app',
        'beat',
        '--loglevel=info',
        '--schedule=celerybeat-schedule'
    ]

    logger.info("Command: %s", ' '.join(cmd))

    # 使用 Popen 启动进程
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=os.getcwd(),
        text=True,
        bufsize=1
    )

    logger.info("Celery Beat started with PID: %d", process.pid)

    # 处理终止信号
    def signal_handler(sig, frame):
        logger.info("Received signal %d, stopping Celery Beat...", sig)
        process.terminate()
        process.wait()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # 实时输出日志
    try:
        for line in process.stdout:
            print(line, end='')
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt, stopping...")
        process.terminate()
        process.wait()

if __name__ == '__main__':
    main()
