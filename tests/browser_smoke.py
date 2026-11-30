"""Optional offline desktop and mobile interaction check (requires Playwright)."""
from pathlib import Path
import os

from playwright.sync_api import expect, sync_playwright


def main():
    page_path = Path("build/risk-desk.html").resolve().as_uri()
    with sync_playwright() as p:
        executable = os.environ.get("CHROMIUM_BINARY")
        browser = p.chromium.launch(executable_path=executable, args=["--no-sandbox"])
        for width, height in [(1280, 800), (390, 844)]:
            context = browser.new_context(offline=True, viewport={"width": width, "height": height})
            page = context.new_page()
            errors, requests = [], []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("request", lambda req: requests.append(req.url) if req.url.startswith(("https://", "http://")) else None)
            page.goto(page_path)
            expect(page.get_by_role("heading", name="Authorization Risk Desk")).to_be_visible()
            expect(page.locator("#budget")).to_contain_text("held-out exceeds")
            expect(page.locator("#counts")).to_contain_text("TP 52")
            selector = page.get_by_label("Model")
            selector.focus()
            page.keyboard.press("Home")
            expect(selector).to_have_value("velocity")
            expect(page.locator("#counts")).to_contain_text("TP 38")
            page.get_by_label("Model").select_option("pytorch_sequence")
            expect(page.locator("#counts")).to_contain_text("TP 39")
            page.get_by_role("combobox", name="Case", exact=True).select_option(index=2)
            page.get_by_text("Inspect point-in-time features and prior attempts").click()
            expect(page.locator("#attempts")).to_contain_text("prior available attempts")
            expect(page.locator("#casefeatures")).to_contain_text("device missing")
            assert not errors and not requests, (errors, requests)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            print(f"PASS offline Chromium {width}x{height}")
            context.close()
        browser.close()


if __name__ == "__main__":
    main()
