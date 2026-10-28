"""
Apply source URL replacements per project decision.
Uses raw asyncpg to ensure audit trail in discovery_metadata.

Changes:
1. UPDATE 8 sources with new list-page URLs (preserve old_url in discovery_metadata)
2. Soft-delete id=49 (Autodesk)
3. Deactivate id=119 (home-touch)
4. Leave id=109 (IoT-CAS) untouched but mark for re-validation
"""
import asyncio
import os
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
import asyncpg

# Chinese Windows consoles default to code page 936: a Chinese log line would
# otherwise raise UnicodeEncodeError and kill the script mid-run.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block on a console tweak
    pass


# (id, action, new_url_or_None)
# action: 'replace', 'soft_delete', 'deactivate', 'mark_revalidating'
PLAN = [
    (60,  'replace',  'https://www.mohurd.gov.cn/xinwen/dfxx/'),
    (102, 'replace',  'https://bim.szu.edu.cn/xwdt.htm'),
    (126, 'replace',  'https://www.ugreen.cn/digitalList.html'),
    (178, 'replace',  'https://www.glodon.com/news/'),
    (181, 'replace',  'https://bim.szu.edu.cn/xwdt.htm'),
    (187, 'replace',  'http://www.cre.tsinghua.edu.cn/zxdt.htm'),
    (188, 'replace',  'https://www.proptechespresso.com/'),
    (196, 'replace',  'https://www.hezhihulian.com/news2/'),
    (49,  'soft_delete', None),    # Autodesk BIM 360 — soft delete
    (119, 'deactivate', None),     # home-touch — no list page
    (109, 'mark_revalidating', None),  # IoT-CAS — keep URL, mark for link_diffusion
]


async def main():
    load_dotenv(dotenv_path='F:/学习/opensearch/info-aggregator/backend/.env')
    db_url = os.getenv('DATABASE_URL')
    if not db_url:
        print('ERROR: DATABASE_URL not loaded. cwd:', os.getcwd())
        print('Looking for .env at:', os.path.abspath('.env'))
        return
    conn = await asyncpg.connect(db_url.replace('postgresql+asyncpg://', 'postgresql://'))
    now_iso = datetime.now(timezone.utc).isoformat()
    print(f'=== source URL replacement started at {now_iso} ===\n')

    summary = {'replace': [], 'soft_delete': [], 'deactivate': [], 'mark_revalidating': []}

    for sid, action, new_url in PLAN:
        # Fetch current state first
        row = await conn.fetchrow(
            'SELECT id, name, url, is_active, status, discovery_metadata FROM sources WHERE id=$1',
            sid
        )
        if not row:
            print(f'  id={sid} {action}: SKIP — not found')
            continue

        existing_meta = row['discovery_metadata'] or {}
        if isinstance(existing_meta, str):
            existing_meta = json.loads(existing_meta)

        old_url = row['url']
        old_active = row['is_active']
        old_status = row['status']

        if action == 'replace':
            meta = {
                **existing_meta,
                'url_replacement_history': existing_meta.get('url_replacement_history', []) + [{
                    'old_url': old_url,
                    'new_url': new_url,
                    'replaced_at': now_iso,
                    'reason': 'single_article_url_replaced_with_list_page',
                    'phase': 'phase_3_url_hygiene',
                }],
                'last_url_replaced_at': now_iso,
            }
            await conn.execute(
                """UPDATE sources
                   SET url = $1,
                       status = 'validating',
                       discovery_metadata = $2::jsonb,
                       updated_at = NOW()
                   WHERE id = $3""",
                new_url, json.dumps(meta, ensure_ascii=False), sid,
            )
            summary['replace'].append((sid, row['name'], old_url, new_url))
            print(f'  ✓ id={sid:3d} {row["name"][:25]:25s}')
            print(f'      OLD: {old_url}')
            print(f'      NEW: {new_url}')

        elif action == 'soft_delete':
            meta = {
                **existing_meta,
                'phase3_soft_delete': {
                    'deleted_at': now_iso,
                    'reason': 'autodesk_apps_spa_no_list_page',
                    'phase': 'phase_3_url_hygiene',
                    'previous_url': old_url,
                    'previous_active': old_active,
                }
            }
            await conn.execute(
                """UPDATE sources
                   SET is_active = false,
                       status = 'quarantined',
                       discovery_metadata = $1::jsonb,
                       updated_at = NOW()
                   WHERE id = $2""",
                json.dumps(meta, ensure_ascii=False), sid,
            )
            summary['soft_delete'].append((sid, row['name']))
            print(f'  ✗ id={sid:3d} SOFT DELETE {row["name"]} — {old_url}')

        elif action == 'deactivate':
            meta = {
                **existing_meta,
                'phase3_deactivation': {
                    'deactivated_at': now_iso,
                    'reason': 'no_blog_or_news_list_page_found',
                    'phase': 'phase_3_url_hygiene',
                    'previous_url': old_url,
                    'previous_active': old_active,
                }
            }
            await conn.execute(
                """UPDATE sources
                   SET is_active = false,
                       status = 'deactivated',
                       discovery_metadata = $1::jsonb,
                       updated_at = NOW()
                   WHERE id = $2""",
                json.dumps(meta, ensure_ascii=False), sid,
            )
            summary['deactivate'].append((sid, row['name']))
            print(f'  ✗ id={sid:3d} DEACTIVATE {row["name"]} — {old_url}')

        elif action == 'mark_revalidating':
            meta = {
                **existing_meta,
                'phase3_link_diffusion_strategy': {
                    'marked_at': now_iso,
                    'reason': 'spa_site_keep_url_rely_on_link_diffusion',
                    'phase': 'phase_3_url_hygiene',
                }
            }
            await conn.execute(
                """UPDATE sources
                   SET status = 'validating',
                       discovery_metadata = $1::jsonb,
                       updated_at = NOW()
                   WHERE id = $2""",
                json.dumps(meta, ensure_ascii=False), sid,
            )
            summary['mark_revalidating'].append((sid, row['name']))
            print(f'  ↻ id={sid:3d} MARK VALIDATING {row["name"]} — SPA, link_diffusion')

    # Final report
    print('\n=== Summary ===')
    for action, items in summary.items():
        print(f'  {action}: {len(items)} sources')

    # Verify final state of all 12 originally active sources
    print('\n=== Post-change state of originally active sources (domain 1) ===')
    rows = await conn.fetch("""
        SELECT id, name, substring(url from 1 for 55) as url,
               is_active, status,
               discovery_metadata->>'last_url_replaced_at' as replaced_at
        FROM sources
        WHERE domain_id = 1 AND id IN (49,60,102,109,119,126,140,178,181,187,188,196)
        ORDER BY id
    """)
    for r in rows:
        flags = []
        if not r['is_active']:
            flags.append(f"inactive/{r['status']}")
        if r['replaced_at']:
            flags.append(f'replaced@{r["replaced_at"][:10]}')
        flag_str = (' [' + ','.join(flags) + ']') if flags else ''
        print(f'  id={r["id"]:3d} | {r["name"][:22]:22s} | {r["url"]:55s} | active={r["is_active"]}{flag_str}')

    await conn.close()


if __name__ == '__main__':
    asyncio.run(main())
