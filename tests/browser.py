import os

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width, height in [(390, 844), (1280, 800)]:
        page = browser.new_page(
            viewport={"width": width, "height": height}, has_touch=True
        )
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
        page.goto("http://localhost:4173")
        page.fill("input[name=password]", os.environ["DEMO_PASS"])
        page.click("button.primary")
        page.wait_for_selector(".tile img")
        page.wait_for_function("document.querySelector('.tile img').naturalWidth>0")
        page.wait_for_timeout(450)
        assert page.evaluate("async()=>!!(await navigator.serviceWorker.ready).active")
        assert (
            page.evaluate(
                "async()=> (await (await fetch('/manifest.webmanifest')).json()).display"
            )
            == "standalone"
        )
        assert "August" in page.locator("h2").first.inner_text()
        page.get_by_role("button", name="Neueste zuerst anzeigen").click()
        page.locator("h2").first.filter(has_text="September").wait_for()
        page.locator(".tile").first.click()
        page.wait_for_selector(".pswp__img:not(.pswp__img--placeholder)")
        with page.expect_download() as download:
            page.click(".pswp__original")
        assert download.value.suggested_filename.endswith(".jpg")
        page.wait_for_timeout(450)
        first = page.locator(".pswp__original").get_attribute("href")
        if width == 390:
            cdp = page.context.new_cdp_session(page)

            def gesture(points, cdp=cdp, page=page):
                for i, xs in enumerate(points):
                    cdp.send(
                        "Input.dispatchTouchEvent",
                        {
                            "type": "touchMove" if i else "touchStart",
                            "touchPoints": [
                                {"x": x, "y": 420, "id": j} for j, x in enumerate(xs)
                            ],
                        },
                    )
                    page.wait_for_timeout(25)
                cdp.send(
                    "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
                )

            gesture([[x] for x in range(345, 35, -25)])
            page.wait_for_timeout(550)
            current = (
                ".pswp__item[aria-hidden=false] .pswp__img:not(.pswp__img--placeholder)"
            )
            before = page.locator(current).first.bounding_box()["width"]
            gesture([[195 - x, 195 + x] for x in range(40, 160, 10)])
            page.wait_for_timeout(550)
            assert page.locator(current).first.bounding_box()["width"] > before
        else:
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(450)
        assert page.locator(".pswp__original").get_attribute("href") != first
        page.keyboard.press("Escape")
        page.wait_for_selector(".pswp", state="detached")
        page.route("**/preview?*", lambda route: route.fulfill(status=503))
        page.locator(".tile").first.click()
        page.wait_for_function(
            "document.querySelector('.pswp__error-msg img')?.naturalWidth>0"
        )
        page.wait_for_timeout(450)
        page.keyboard.press("Escape")
        page.wait_for_selector(".pswp", state="detached")
        for i in range(5):
            page.eval_on_selector(".scroll", "el=>el.scrollTop=el.scrollHeight")
            page.wait_for_timeout(350)
        assert page.locator(".tile").count() < 145
        assert "August" in page.locator("h2").last.inner_text()

        def many_folders(route):
            response = route.fetch()
            data = response.json()
            data["items"] += [f"Test {i}" for i in range(40)] + ["Z" * 100]
            route.fulfill(response=response, json=data)

        page.route("**/api/folders?parent=&*", many_folders)
        page.get_by_text("Ordner", exact=True).first.click()
        page.get_by_text("Z" * 100).wait_for()
        folders = page.locator(".folders")
        first = folders.locator("button").first.bounding_box()
        second = folders.locator("button").nth(1).bounding_box()
        assert (first["y"] == second["y"]) == (width > 700)
        assert folders.evaluate("el => el.scrollWidth <= el.clientWidth")
        if width == 390:
            page.set_viewport_size({"width": 844, "height": 390})
            assert folders.evaluate(
                "el => el.children[0].offsetTop === el.children[1].offsetTop"
            )
            page.set_viewport_size({"width": width, "height": height})
        page.get_by_text("Z" * 100).scroll_into_view_if_needed()
        assert page.locator(".scroll").evaluate("el => el.scrollTop > 0")
        page.get_by_text("Alpen", exact=True).click()
        page.get_by_text("Herbst", exact=True).wait_for()
        page.fill("input[type=search]", "Bild 001")
        page.wait_for_timeout(600)
        assert page.locator(".tile").count() == 1
        page.select_option("select[aria-label=Jahr]", "2020")
        page.get_by_text("Keine Fotos gefunden").wait_for()
        page.click("[aria-label=Farbschema]")
        page.click("[aria-label=Abmelden]")
        page.wait_for_selector("input[name=password]")
        assert page.evaluate("async()=> (await caches.keys()).length") == 0
        assert not errors, errors
        print(width, "OK")
        page.close()
