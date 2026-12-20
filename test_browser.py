"""Browser test for archived file navigation, hash checking and downloads."""
import datetime as dt, functools, http.server, threading, tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
import archive
from test_archive import sample
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp); site=root/"site"; site.mkdir(); (site/"index.html").write_bytes(sample("2026-12-18"))
    folder=root/"archive";folder.mkdir();entries={}
    for day in ["2026-12-18","2026-12-17"]:
        archive.add_snapshot(folder,entries,sample(day),dt.date(2026,12,20))
    archive.write_index(folder,entries,dt.date(2026,12,20))
    archive.publish(site,folder)
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(http.server.SimpleHTTPRequestHandler,directory=site))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(args=["--no-sandbox"])
            page=browser.new_page(accept_downloads=True)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#archive-nav a").click()
            page.frame_locator("#frame").locator("h1").wait_for()
            assert "2026-12-18" in page.locator("#status").inner_text()
            page.locator("#prev").click()
            page.frame_locator("#frame").locator("p").filter(has_text="2026-12-17").wait_for()
            assert page.locator("#next").is_enabled()
            with page.expect_download() as d: page.locator("#download").click()
            assert d.value.suggested_filename=="US-market-2026-12-17.html"
            assert Path(d.value.path()).read_bytes()==sample("2026-12-17")
            page.locator("#next").click()
            page.frame_locator("#frame").locator("p").filter(has_text="2026-12-18").wait_for()
            assert page.locator("#next").is_disabled()
            browser.close()
        print("BROWSER TEST PASS")
    finally: server.shutdown()
