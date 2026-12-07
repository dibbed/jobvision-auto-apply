import pytest
import jobvision_auto_apply as app

# Hand-labelled synthetic fixtures, not a representative live job dataset.
@pytest.mark.parametrize("location,title,expected", [
    ("تهران", "Internal Tools Developer", False),
    ("گرگان", "International Python Developer", True),
    ("گرگان", "Python Intern", False),
    ("گركان، گلستان", "توسعه دهنده", True),
    ("تهران، دور کاری", "Python Developer", True),
    ("تهران، دورکاری ندارد", "Python Developer", False),
    ("تهران، بدون امکان دورکاری", "Python Developer", False),
    ("تهران", "کار آموز دورکاری", False),
    ("تهران", "Remote Backend Developer", True),
    ("تهران", "Not remote developer", False),
    ("تهران", "Remote sensing engineer", False),
    ("تهران", "Python Developer", False),
    ("گلستان", "Python Developer", True),
    ("تهران، غیرحضوری", "Python Developer", True),
])
def test_synthetic_location_labels(location, title, expected):
    assert app.job_matches_location_filter(location, title)[0] is expected

@pytest.mark.parametrize("url,expected", [
    ("/jobs/123/backend", "123"),
    ("https://jobvision.ir/jobs/123", "123"),
    ("https://www.jobvision.ir/jobs/123", "123"),
    ("https://evil.invalid/jobs/123", ""),
    ("//evil.invalid/jobs/123", ""),
    ("https://jobvision.ir@evil.invalid/jobs/123", ""),
    ("https://jobvision.ir:444/jobs/123", ""),
    ("/jobs/123evil", ""),
    ("/redirect?next=/jobs/123", ""),
    ("http://jobvision.ir/jobs/123", ""),
])
def test_job_id_requires_expected_origin_and_path(url, expected):
    assert app.extract_job_id_from_url(url) == expected

def test_redirect_outside_service_stops(monkeypatch):
    from unittest.mock import MagicMock
    page = MagicMock()
    page.goto.return_value.status = 200
    page.url = "https://evil.invalid/"
    assert app.goto_with_retry(page, app.config.BASE_URL) is False
    page.goto.assert_called_once()

def test_offline_chromium_card_and_button_association():
    import os
    if os.getenv("TEST_BROWSER") != "1":
        pytest.skip("Set TEST_BROWSER=1 to run offline Chromium fixtures")
    from playwright.sync_api import sync_playwright
    html = """<html><body>
      <section><div><a href="/jobs/123/backend">Python Developer</a></div>
        <div>Example Company</div><div>گرگان</div><button>ارسال رزومه</button></section>
      <section><div><a href="/jobs/124/backend">Python Intern</a></div>
        <div>Example Company</div><div>گرگان</div><button>ارسال رزومه</button></section>
      <section><div><a href="/jobs/125/backend">Backend Developer</a></div>
        <div>Example Company</div><div>تهران، بدون امکان دورکاری</div><button>ارسال رزومه</button></section>
      <section><a href="/jobs/126/a">Backend Developer</a>
        <a href="/jobs/127/b">Python Developer</a><button>ارسال رزومه</button></section>
      <section><a href="https://evil.invalid/jobs/128">Remote Developer</a>
        <button>ارسال رزومه</button></section>
      </body></html>"""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content(html)
            assert [x.job_id for x in app.collect_job_cards(page)] == ["123"]
            assert {job_id for job_id, _ in app.get_apply_buttons(page)} == {"123", "124", "125"}
        finally:
            browser.close()
