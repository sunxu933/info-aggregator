"""One-off: can playwright 1.60 drive the locally installed chromium-1243?

The bundled browser revision (1223) is missing and the CDN download is
running at ~1.7 MB/min. The machine already has chromium-1243 on disk; if
playwright can drive it via ``executable_path``, we do not need the download
at all.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

CANDIDATES = [
    Path.home() / "AppData/Local/ms-playwright/chromium-1243/chrome-win64/chrome.exe",
    Path.home()
    / "AppData/Local/ms-playwright/chromium_headless_shell-1243"
    / "chrome-headless-shell-win64/chrome-headless-shell.exe",
]


async def probe(exe: Path) -> bool:
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    try:
        browser = await pw.chromium.launch(
            headless=True,
            executable_path=str(exe),
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = await browser.new_page()
        await page.set_content("<html><body><h1 id=x>hello</h1></body></html>")
        text = await page.inner_text("#x")
        await browser.close()
        print(f"  OK  {exe.name} -> 渲染成功, 取到文本: {text!r}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL {exe.name} -> {type(exc).__name__}: {str(exc)[:180]}")
        return False
    finally:
        await pw.stop()


async def main() -> None:
    print("=== 用本地 chromium-1243 驱动 playwright 1.60 ===")
    ok = False
    for exe in CANDIDATES:
        if not exe.exists():
            print(f"  跳过 {exe.name} (不存在)")
            continue
        ok = await probe(exe) or ok
    print()
    print("结论:", "可以用本地 chromium, 不必等 CDN 下载" if ok else "本地 chromium 不可用, 需要等下载完成")


asyncio.run(main())
