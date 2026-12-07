# -*- coding: utf-8 -*-
"""
JobVision Auto-Apply: automatically apply to recommended jobs that match
دورکاری (remote), گلستان (Golestan), or گرگان (Gorgan).
Uses Playwright for browser automation; optional Gemini for scoring.
"""

import argparse
import csv
import json
import io
import os
import tempfile
import logging
import re
import sys
import time
import unicodedata
from urllib.parse import urlsplit, urljoin
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright, Error as PlaywrightError
from filelock import FileLock, Timeout as LockTimeout

import config

# --- Logging ---
LOG_FILE = config.LOGS_DIR / "jobvision_auto_apply.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


@dataclass
class JobItem:
    """Single job card data from the recommended jobs list."""

    title: str
    company: str
    location: str
    job_url: str
    job_id: str
    raw_text: str = ""
    is_remote: bool = False
    is_golestan_or_gorgan: bool = False
    match_reason: str = ""


@dataclass
class ApplicationRecord:
    """One sent application record for applications.json/csv."""

    job_id: str
    title: str
    company: str
    location: str
    job_url: str
    applied_at: str
    gemini_score: int = -1
    gemini_reason: str = ""


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, path)
    finally:
        Path(staging).unlink(missing_ok=True)


def _write_json(path: Path, value) -> None:
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Unable to read state: {path.name}. Repair it before continuing.") from exc


def load_sent_jobs() -> set[str]:
    data = _read_json(config.SENT_JOBS_FILE, {"job_ids": []})
    if not isinstance(data, dict) or not isinstance(data.get("job_ids"), list) or not all(isinstance(j, str) and j for j in data["job_ids"]):
        raise ValueError("Invalid sent_jobs.json")
    return set(data["job_ids"])


def save_sent_jobs(job_ids: set[str]) -> None:
    _write_json(config.SENT_JOBS_FILE, {"job_ids": sorted(job_ids), "updated": datetime.now().isoformat()})


def load_applications() -> list[dict]:
    data = _read_json(config.APPLICATIONS_JSON, [])
    if not isinstance(data, list) or not all(isinstance(r, dict) and isinstance(r.get("job_id"), str) and r["job_id"] for r in data):
        raise ValueError("Invalid applications.json")
    return data


def append_application(record: ApplicationRecord) -> None:
    """JSON is authoritative; CSV is an atomically regenerated export."""
    apps = load_applications()
    if not any(row["job_id"] == record.job_id for row in apps):
        apps.append(asdict(record))
    _write_json(config.APPLICATIONS_JSON, apps)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(ApplicationRecord.__dataclass_fields__), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(apps)
    _atomic_text(config.APPLICATIONS_CSV, output.getvalue())


def load_pending_jobs() -> dict:
    data = _read_json(config.PENDING_JOBS_FILE, {})
    if not isinstance(data, dict) or not all(isinstance(row, dict) and row.get("job_id") == key for key, row in data.items()):
        raise ValueError("Invalid pending_jobs.json")
    return data


def _blocked_ids() -> set[str]:
    return load_sent_jobs() | {row["job_id"] for row in load_applications()} | set(load_pending_jobs())


def attempt_application(job: JobItem, button, score: int, reason: str) -> None:
    """Persist an uncertain attempt before any external click."""
    pending = load_pending_jobs()
    if job.job_id in _blocked_ids():
        raise RuntimeError("Job already recorded or awaiting confirmation")
    record = ApplicationRecord(
        job_id=job.job_id, title=job.title, company=job.company,
        location=job.location, job_url=job.job_url,
        applied_at=datetime.now().isoformat(), gemini_score=score, gemini_reason=reason,
    )
    pending[job.job_id] = asdict(record)
    _write_json(config.PENDING_JOBS_FILE, pending)
    # A click alone is not proof of submission. On any failure the pending
    # record remains and prevents automatic duplicate attempts.
    button.click()


def resolve_pending(job_id: str, *, confirmed: bool) -> None:
    with FileLock(str(config.RUN_LOCK), timeout=0):
        pending = load_pending_jobs()
        if job_id not in pending:
            raise ValueError("No matching pending job")
        sent = load_sent_jobs()
        applications = load_applications()
        if confirmed:
            record = ApplicationRecord(**pending[job_id])
            record.applied_at = datetime.now().isoformat()
            append_application(record)
            sent.add(job_id)
            save_sent_jobs(sent)
        elif job_id in sent or any(row["job_id"] == job_id for row in applications):
            raise ValueError("Cannot release a recorded confirmed application")
        del pending[job_id]
        _write_json(config.PENDING_JOBS_FILE, pending)


def _service_url(url: str) -> bool:
    if not isinstance(url, str) or not url or "\\" in url or any(ord(c) < 32 for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https"
                and parsed.hostname in {"jobvision.ir", "www.jobvision.ir"}
                and parsed.port in (None, 443)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def extract_job_id_from_url(url: str) -> str:
    """Accept only a numeric job path on the expected HTTPS service."""
    if not isinstance(url, str) or not url or "\\" in url or any(ord(c) < 32 for c in url):
        return ""
    if url.startswith("/") and not url.startswith("//"):
        url = urljoin(config.BASE_URL, url)
    if not _service_url(url):
        return ""
    match = re.match(r"^/jobs/([0-9]+)(?:/|$)", urlsplit(url).path)
    return match.group(1) if match else ""


def _normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(str.maketrans({
        "ي": "ی", "ى": "ی", "ك": "ک", "\u200c": " ", "\u200d": " "
    })).casefold()
    return re.sub(r"\s+", " ", text).strip()


def _is_intern(text: str) -> bool:
    return bool(re.search(r"\b(?:intern|internship|internships)\b|کار\s*آموز", text))


def _is_remote(text: str) -> bool:
    remote = r"(?:دور\s*کاری|غیر\s*حضوری|\bremote\b|ریموت)"
    negative = (r"(?:بدون\s*(?:امکان\s*)?|عدم\s*(?:امکان\s*)?|\bnot\s+|\bno\s+)"
                + remote + r"|" + remote + r"\s*(?:ندارد|نیست|ممنوع|sensing\b)")
    return bool(re.search(remote, text)) and not re.search(negative, text)


def _is_local(text: str) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(_normalized(kw)) + r"(?!\w)", text)
               for kw in config.ACCEPTED_LOCATION_KEYWORDS if _normalized(kw) != "دورکاری")


def job_matches_location_filter(location_text: str, title: str) -> tuple[bool, str]:
    location, title = _normalized(location_text), _normalized(title)
    if _is_intern(location + " " + title):
        return False, "skip: internship"
    if _is_local(location):
        return True, "accept: local"
    if _is_remote(location + " " + title):
        return True, "accept: remote"
    return False, "skip: not in accepted locations"


def collect_job_cards(page: Page) -> list[JobItem]:
    """
    From current recommended-jobs page, collect all job cards.
    Uses data from links and surrounding text for location/دورکاری.
    """
    items: list[JobItem] = []
    # Job links: a[href*='/jobs/']
    locator = page.locator('a[href*="/jobs/"]').filter(has_not=page.locator("img"))
    n = locator.count()
    for i in range(n):
        node = locator.nth(i)
        try:
            href = node.get_attribute("href") or ""
            if "/jobs/" not in href:
                continue
            title = node.inner_text().strip() or ""
            if not title or _is_intern(_normalized(title)):
                continue
            job_id = extract_job_id_from_url(href)
            if not job_id:
                continue
            full_url = urljoin(config.BASE_URL, href)
            # Find parent card container to get company + location
            card = node.locator("xpath=ancestor::*[.//button[contains(., 'ارسال رزومه')]][1]").first
            if card.count() == 0:
                card = node.locator("xpath=ancestor::*[contains(@class, 'cursor-pointer') or name()='generic'][position()>=3][position()<=8]").first
            raw_text = ""
            company = ""
            location = ""
            if card.count() > 0:
                raw_text = card.inner_text() or ""
                # Simple heuristic: second line often company; line with city name is location
                lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                for line in lines:
                    if line == title:
                        continue
                    normalized = _normalized(line)
                    if (_is_local(normalized) or _is_remote(normalized) or
                        re.search(r"گرگان|گلستان|تهران|مشهد|دور\s*کاری|پاره\s*وقت|تمام\s*وقت|حضوری|remote", normalized)):
                        location = (location + " " + line).strip()
                    elif not company and len(line) < 80:
                        company = line
            job_item = JobItem(
                title=title,
                company=company or "—",
                location=location or "—",
                job_url=full_url,
                job_id=job_id,
                raw_text=raw_text,
            )
            matches, reason = job_matches_location_filter(location, title)
            job_item.is_remote = _is_remote(_normalized(location + " " + title))
            job_item.is_golestan_or_gorgan = _is_local(_normalized(location))
            job_item.match_reason = reason
            if matches:
                items.append(job_item)
        except Exception as e:
            logger.debug("Skip card %s: %s", i, e)
            continue
    return items


def get_apply_buttons(page: Page) -> list[tuple[str, any]]:
    """Get (job_id, button_handle) for each 'ارسال رزومه' in current list."""
    results = []
    buttons = page.get_by_role("button", name=re.compile("ارسال رزومه"))
    for i in range(buttons.count()):
        btn = buttons.nth(i)
        try:
            card = btn.locator("xpath=ancestor::*[.//a[contains(@href,'/jobs/')]][1]").first
            if card.count() > 0:
                links = card.locator('a[href*="/jobs/"]')
                ids = {extract_job_id_from_url(links.nth(j).get_attribute("href") or "")
                       for j in range(links.count())}
                if len(ids) == 1 and "" not in ids:
                    results.append((next(iter(ids)), btn))
        except Exception:
            continue
    return results


def goto_with_retry(page: Page, url: str) -> bool:
    """Navigate with retries and timeout."""
    if not _service_url(url):
        return False
    for attempt in range(1, config.GOTO_RETRIES + 1):
        try:
            response = page.goto(url, timeout=config.NAVIGATION_TIMEOUT_MS, wait_until="domcontentloaded")
            if response is not None and 400 <= response.status < 500:
                logger.warning("Navigation rejected with HTTP %s; stopping", response.status)
                return False
            if response is not None and response.status >= 500:
                if attempt < config.GOTO_RETRIES:
                    time.sleep(config.GOTO_RETRY_DELAY_SEC)
                continue
            if response is None or not _service_url(page.url):
                logger.warning("Navigation did not establish the expected service origin")
                return False
            page.wait_for_timeout(min(1000, config.PAGE_LOAD_WAIT_MS))
            return True
        except PlaywrightError as e:
            logger.warning("Goto attempt %s failed: %s", attempt, e)
            if attempt < config.GOTO_RETRIES:
                time.sleep(config.GOTO_RETRY_DELAY_SEC)
    return False


def check_logged_in(page: Page) -> bool:
    """Return True if we see logged-in menu (e.g. رزومه های ارسال شده) and no 'ورود | ثبت نام'."""
    try:
        if page.get_by_role("button", name=re.compile("ورود")).count() > 0:
            return False
        if page.locator("text=رزومه های ارسال شده").count() > 0 or page.locator("text=مشاغل پیشنهادی").count() > 0:
            return True
        return False
    except Exception:
        return False


def gemini_should_apply(title: str, company: str, location: str, raw_snippet: str) -> tuple[bool, int, str]:
    """
    Call Gemini to get apply (yes/no), score 0-100, and short reason.
    If GEMINI_API_KEY not set, returns (True, -1, "").
    """
    if not config.GEMINI_API_KEY:
        return True, -1, ""
    try:
        from google import genai
        prompt = f"""You are a job application filter. Given this job:
Title: {title}
Company: {company}
Location: {location}
Snippet: {raw_snippet[:500]}

Rules: Prefer دورکاری (remote), گلستان, گرگان. Reject only if clearly irrelevant (e.g. unrelated field).
Respond in JSON only: {{ "apply": true or false, "score": 0-100, "reason": "short reason in Persian or English" }}"""
        with genai.Client(api_key=config.GEMINI_API_KEY, http_options={"timeout": 30000}) as client:
            for attempt in range(1, config.GEMINI_RETRIES + 1):
                try:
                    resp = client.models.generate_content(
                        model=config.GEMINI_MODEL, contents=prompt,
                        config={"response_mime_type": "application/json"},
                    )
                    obj = json.loads(resp.text or "")
                    apply = obj.get("apply")
                    score = obj.get("score")
                    if type(apply) is not bool or type(score) is not int or not 0 <= score <= 100:
                        raise ValueError("Invalid Gemini decision schema")
                    reason = str(obj.get("reason", ""))[:200]
                    return apply and score >= config.GEMINI_APPLY_THRESHOLD, score, reason
                except Exception:
                    logger.debug("Gemini attempt %s failed", attempt)
                    if attempt < config.GEMINI_RETRIES:
                        time.sleep(config.GEMINI_RETRY_DELAY_SEC)
        return False, -1, "gemini_error"
    except Exception:
        logger.warning("Configured Gemini filter unavailable; application blocked.")
        return False, -1, "gemini_unavailable"


def save_page_html_for_debug(page: Page, prefix: str = "error") -> None:
    """Save current page HTML for debugging."""
    if not config.DEBUG_HTML_ENABLED:
        return
    try:
        path = config.DEBUG_HTML_DIR / f"{prefix}_{int(time.time())}.html"
        path.write_text(page.content(), encoding="utf-8")
        logger.info("Saved debug HTML: %s", path)
    except Exception as e:
        logger.warning("Could not save debug HTML: %s", e)


def run(dry_run: bool = True, headless: bool = True) -> None:
    """Serialize runs; corrupted state blocks submissions before browser launch."""
    with FileLock(str(config.RUN_LOCK), timeout=0):
        _run(dry_run=dry_run, headless=headless)


def _run(dry_run: bool, headless: bool) -> None:
    sent = _blocked_ids()
    if not dry_run and load_pending_jobs():
        raise RuntimeError("Review pending applications before attempting another submission.")
    applied_this_run = 0
    skipped_filter = 0
    skipped_already = 0
    errors = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(locale="fa-IR", viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.set_default_timeout(config.DEFAULT_TIMEOUT_MS)

        try:
            if not goto_with_retry(page, config.BASE_URL):
                logger.error("Failed to open base URL")
                save_page_html_for_debug(page, "goto_fail")
                raise RuntimeError("Failed to open base URL")
            if not check_logged_in(page):
                logger.warning("Not logged in. Please log in in the browser window and press Enter here when done.")
                if not headless:
                    input()
                    if not check_logged_in(page):
                        raise RuntimeError("Login not confirmed")
                else:
                    logger.error("Cannot wait for login in headless mode. Run without --headless to log in.")
                    raise RuntimeError("Login required")
            if not goto_with_retry(page, config.RECOMMENDED_JOBS_URL):
                logger.error("Failed to open recommended jobs")
                save_page_html_for_debug(page, "recommended_fail")
                raise RuntimeError("Failed to open recommended jobs")

            for page_num in range(1, config.MAX_PAGES + 1):
                page.wait_for_timeout(config.PAGE_LOAD_WAIT_MS)
                cards = collect_job_cards(page)
                buttons_by_id = {}
                for jid, btn in get_apply_buttons(page):
                    buttons_by_id.setdefault(jid, []).append(btn)

                for job in cards:
                    if job.job_id in sent:
                        skipped_already += 1
                        continue
                    if "skip:" in job.match_reason:
                        skipped_filter += 1
                        continue
                    # Optional Gemini
                    do_apply, score, reason = gemini_should_apply(
                        job.title, job.company, job.location, job.raw_text[:600]
                    )
                    if not do_apply:
                        skipped_filter += 1
                        logger.info("Gemini skip: %s | %s | %s", job.title, score, reason)
                        continue
                    buttons = buttons_by_id.get(job.job_id, [])
                    if len(buttons) != 1:
                        continue
                    if dry_run:
                        logger.info("[DRY-RUN] Would apply: %s | %s | %s", job.title, job.company, job.location)
                        applied_this_run += 1
                        sent.add(job.job_id)  # in-memory deduplication only
                        continue
                    # Re-resolve the button immediately before the action.
                    matches = [button for jid, button in get_apply_buttons(page) if jid == job.job_id]
                    if len(matches) != 1:
                        continue
                    attempt_application(job, matches[0], score, reason)
                    logger.warning("Application attempt recorded as pending for %s; verify on JobVision before continuing.", job.job_id)
                    # No verified success signal is available in this integration.
                    # Stop after one uncertain external action, rather than
                    # claiming a successful application or repeating clicks.
                    return

                # Next page: pagination has listitem with links "1", "2", "3", "آخرین"
                next_page_num = page_num + 1
                next_link = page.locator("listitem >> a").nth(next_page_num - 1)
                if next_link.count() == 0:
                    break
                try:
                    next_link.click()
                except Exception:
                    break

        except Exception as e:
            logger.exception("Run error: %s", e)
            save_page_html_for_debug(page, "run_error")
            raise
        finally:
            browser.close()

    # Summary
    logger.info(
        "Summary: previewed=%s, skipped_filter=%s, skipped_already=%s, errors=%s",
        applied_this_run, skipped_filter, skipped_already, errors,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="JobVision Auto-Apply (دورکاری، گلستان، گرگان)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default); do not change application records")
    mode.add_argument("--apply", action="store_true", help="Explicitly attempt one submission, then require manual review")
    mode.add_argument("--confirm-job", metavar="ID", help="Mark a pending job confirmed after checking JobVision")
    mode.add_argument("--release-pending", metavar="ID", help="Release a pending job only after verifying no application was sent")
    parser.add_argument("--headless", action="store_true", default=False, help="Run browser headless")
    args = parser.parse_args()
    try:
        if args.confirm_job:
            resolve_pending(args.confirm_job, confirmed=True)
        elif args.release_pending:
            resolve_pending(args.release_pending, confirmed=False)
        else:
            run(dry_run=not args.apply, headless=args.headless)
    except LockTimeout:
        logger.error("Another JobVision operation is running.")
        raise SystemExit(1) from None
    except Exception as exc:
        logger.error("Operation failed: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
