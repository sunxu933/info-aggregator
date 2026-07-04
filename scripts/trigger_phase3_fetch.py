"""Manually dispatch fetch_source_task for the 8 newly-replaced sources to validate URLs immediately."""
import asyncio
import os
from dotenv import load_dotenv
load_dotenv(dotenv_path='F:/学习/opensearch/info-aggregator/backend/.env')

import sys
sys.path.insert(0, 'F:/学习/opensearch/info-aggregator/backend')
from app.tasks.celery_app import celery_app

NEW_SOURCES = [
    (60,  'mohurd /xinwen/dfxx/'),
    (102, 'bim.szu.edu.cn/xwdt.htm'),
    (126, 'ugreen.cn/digitalList.html'),
    (178, 'glodon.com/news/'),
    (181, 'bim.szu.edu.cn/xwdt.htm (same as 102)'),
    (187, 'cre.tsinghua.edu.cn/zxdt.htm'),
    (188, 'proptechespresso.com/'),
    (196, 'hezhihulian.com/news2/'),
]

async def main():
    # Use sync celery dispatch — no async needed
    dispatched = []
    for sid, label in NEW_SOURCES:
        result = celery_app.send_task('app.tasks.fetch_tasks.fetch_source_task', args=[sid])
        dispatched.append((sid, result.id, label))
        print(f'  ✓ dispatched fetch_source_task(source_id={sid}) → task_id={result.id} ({label})')
    print(f'\n{len(dispatched)} tasks dispatched. Worker PID should pick up shortly.')
    print('Watch: F:\\学习\\opensearch\\info-aggregator\\backend\\logs\\celery-worker.log')

if __name__ == '__main__':
    import asyncio
    asyncio.run(main())
