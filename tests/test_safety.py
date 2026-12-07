import json
from unittest.mock import MagicMock

import pytest
from google import genai
from filelock import FileLock, Timeout

import jobvision_auto_apply as app
import config


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    for name, filename in {
        "SENT_JOBS_FILE":"sent_jobs.json",
        "APPLICATIONS_JSON":"applications.json",
        "APPLICATIONS_CSV":"applications.csv",
        "PENDING_JOBS_FILE":"pending_jobs.json",
        "RUN_LOCK":".run.lock",
    }.items():
        monkeypatch.setattr(config, name, tmp_path / filename)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "GEMINI_RETRY_DELAY_SEC", 0)
    monkeypatch.setattr(config, "DEBUG_HTML_ENABLED", False)


@pytest.fixture
def job():
    return app.JobItem("Developer","Company","گرگان","https://jobvision.ir/jobs/123","123")


def test_atomic_replace_failure_preserves_existing_state(monkeypatch):
    app.save_sent_jobs({"123"})
    before = config.SENT_JOBS_FILE.read_bytes()
    def fail(*args):
        raise OSError("disk error")
    monkeypatch.setattr(app.os,"replace",fail)
    with pytest.raises(OSError):
        app.save_sent_jobs({"456"})
    assert config.SENT_JOBS_FILE.read_bytes() == before
    assert not list(config.SENT_JOBS_FILE.parent.glob(".state-*.tmp"))


def test_corrupt_state_stops_before_browser(monkeypatch):
    config.SENT_JOBS_FILE.write_text("{bad")
    launch = MagicMock()
    monkeypatch.setattr(app, "sync_playwright", launch)
    with pytest.raises(RuntimeError, match="Unable to read state"):
        app.run(dry_run=False)
    launch.assert_not_called()


def test_pending_is_persisted_before_click_and_failure_does_not_repeat(job):
    btn=MagicMock()
    def fail():
        assert "123" in app.load_pending_jobs()
        raise RuntimeError("uncertain click")
    btn.click.side_effect=fail
    with pytest.raises(RuntimeError,match="uncertain click"):
        app.attempt_application(job,btn,70,"ok")
    assert app.load_sent_jobs() == set()
    assert app.load_applications() == []
    with pytest.raises(RuntimeError,match="awaiting confirmation"):
        app.attempt_application(job,btn,70,"ok")
    assert btn.click.call_count == 1


def test_manual_reconciliation_is_idempotent_after_partial_save(job, monkeypatch):
    app.attempt_application(job, MagicMock(), 70, "ok")
    real = app.save_sent_jobs
    def fail(_):
        raise OSError("disk")
    monkeypatch.setattr(app,"save_sent_jobs",fail)
    with pytest.raises(OSError):
        app.resolve_pending("123",confirmed=True)
    assert len(app.load_applications()) == 1
    assert "123" in app.load_pending_jobs()
    monkeypatch.setattr(app,"save_sent_jobs",real)
    app.resolve_pending("123",confirmed=True)
    assert app.load_sent_jobs() == {"123"}
    assert len(app.load_applications()) == 1
    assert app.load_pending_jobs() == {}
    assert len(config.APPLICATIONS_CSV.read_text(encoding="utf-8").splitlines()) == 2


def test_release_requires_pending_and_cannot_release_confirmed(job):
    app.attempt_application(job,MagicMock(),-1,"")
    app.resolve_pending("123",confirmed=False)
    assert app.load_pending_jobs() == {}
    app.attempt_application(job,MagicMock(),-1,"")
    app.save_sent_jobs({"123"})
    with pytest.raises(ValueError):
        app.resolve_pending("123",confirmed=False)


@pytest.mark.parametrize("response", [
    '{"apply":"false","score":99}', '{"apply":true,"score":999}',
    '{"apply":true,"score":"90"}', '{"score":99}', 'not json',
])
def test_configured_gemini_invalid_response_fails_closed(monkeypatch,response):
    monkeypatch.setattr(config,"GEMINI_API_KEY","test-only")
    model = MagicMock()
    model.generate_content.return_value.text=response
    client=MagicMock()
    client.__enter__.return_value.models=model
    monkeypatch.setattr(genai,"Client",lambda *a,**kw:client)
    assert app.gemini_should_apply("a","b","c","d")[0] is False


def test_gemini_failure_and_valid_response(monkeypatch):
    monkeypatch.setattr(config,"GEMINI_API_KEY","test-only")
    model=MagicMock()
    client=MagicMock()
    client.__enter__.return_value.models=model
    monkeypatch.setattr(genai,"Client",lambda *a,**kw:client)
    model.generate_content.side_effect=RuntimeError("provider down")
    assert app.gemini_should_apply("a","b","c","d")[0] is False
    model.generate_content.side_effect=None
    model.generate_content.return_value.text='{"apply":true,"score":90,"reason":"match"}'
    assert app.gemini_should_apply("a","b","c","d") == (True,90,"match")


def test_no_key_means_filter_disabled():
    assert app.gemini_should_apply("a","b","c","d") == (True,-1,"")


def test_dry_run_never_writes_application_records(monkeypatch, job):
    pw=MagicMock()
    browser=pw.__enter__.return_value.chromium.launch.return_value
    page=browser.new_context.return_value.new_page.return_value
    page.locator.return_value.nth.return_value.count.return_value=0
    monkeypatch.setattr(app,"sync_playwright",lambda:pw)
    monkeypatch.setattr(app,"goto_with_retry",lambda *a:True)
    monkeypatch.setattr(app,"check_logged_in",lambda *a:True)
    monkeypatch.setattr(app,"collect_job_cards",lambda *a:[job,job])
    btn=MagicMock()
    monkeypatch.setattr(app,"get_apply_buttons",lambda *a:[("123",btn)])
    app.run(dry_run=True)
    btn.click.assert_not_called()
    for path in (config.SENT_JOBS_FILE,config.APPLICATIONS_JSON,config.APPLICATIONS_CSV,config.PENDING_JOBS_FILE):
        assert not path.exists()
    browser.close.assert_called_once()


def test_live_attempt_stops_after_one_unconfirmed_click(monkeypatch,job):
    pw=MagicMock()
    browser=pw.__enter__.return_value.chromium.launch.return_value
    monkeypatch.setattr(app,"sync_playwright",lambda:pw)
    monkeypatch.setattr(app,"goto_with_retry",lambda *a:True)
    monkeypatch.setattr(app,"check_logged_in",lambda *a:True)
    monkeypatch.setattr(app,"collect_job_cards",lambda *a:[job,job])
    btn=MagicMock()
    monkeypatch.setattr(app,"get_apply_buttons",lambda *a:[("123",btn)])
    app.run(dry_run=False)
    assert btn.click.call_count == 1
    assert "123" in app.load_pending_jobs()
    assert not app.load_sent_jobs()
    with pytest.raises(RuntimeError,match="Review pending"):
        app.run(dry_run=False)
    assert btn.click.call_count == 1
    browser.close.assert_called_once()


def test_parallel_run_rejected_before_browser(monkeypatch):
    launch=MagicMock()
    monkeypatch.setattr(app,"sync_playwright",launch)
    with FileLock(str(config.RUN_LOCK)):
        with pytest.raises(Timeout):
            app.run()
    launch.assert_not_called()


def test_http_429_is_not_retried():
    page=MagicMock()
    page.goto.return_value.status=429
    assert app.goto_with_retry(page,"https://example.invalid") is False
    page.goto.assert_called_once()
