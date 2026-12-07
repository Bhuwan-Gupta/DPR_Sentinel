import logging
from pathlib import Path
import signal
import subprocess
from time import sleep

import psycopg

from .db import connect
from .docling_layout import warmup
from .extract import extract_document
from .analysis_jobs import execute_run
from .reports import execute_export

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
CLAIM_SECONDS = 30
READY = Path("/tmp/sentinel-worker-ready")


def probe():
    with connect() as conn:
        conn.execute("SELECT 1")


def mark_failed(conn, job):
    conn.execute("UPDATE job SET status = 'failed' WHERE id = %s", (job["id"],))
    if job["run_id"]:
        conn.execute("""UPDATE analysis_run SET status='failed',completed_at=clock_timestamp(),
                        errors='[{"code":"analysis_failed","detail":"Comparison failed after three attempts."}]'
                        WHERE id=%s""", (job["run_id"],))
    if job["export_id"]:
        conn.execute("UPDATE report_export SET status='failed' WHERE id=%s", (job["export_id"],))
    if job["document_id"]:
        conn.execute(
            "UPDATE page SET status = 'failed', issue = 'extraction_failed' WHERE document_id = %s",
            (job["document_id"],),
        )


def claim_job(conn):
    job = conn.execute(
        """SELECT id, kind, document_id, run_id, export_id, attempts FROM job
           WHERE status IN ('queued', 'running') AND available_at <= now()
           ORDER BY available_at, id LIMIT 1 FOR UPDATE SKIP LOCKED"""
    ).fetchone()
    if job is None:
        return None
    if job["attempts"] == MAX_ATTEMPTS:
        mark_failed(conn, job)
        return job
    job["attempts"] += 1
    conn.execute(
        """UPDATE job SET status = 'running', attempts = %s,
           available_at = clock_timestamp() + %s * interval '1 second' WHERE id = %s""",
        (job["attempts"], CLAIM_SECONDS, job["id"]),
    )
    return job


def process_one(run_probe=probe, run_extraction=extract_document):
    with connect() as conn:
        # Commit the attempt even if the process is interrupted during extraction.
        with conn.transaction():
            job = claim_job(conn)
        if job is None:
            return False
        active = conn.execute(
            """SELECT 1 FROM job WHERE id = %s AND status = 'running' AND attempts = %s
               FOR UPDATE SKIP LOCKED""", (job["id"], job["attempts"]),
        ).fetchone()
        if not active:
            return True
        try:
            with conn.transaction():
                if job["kind"] == "probe":
                    run_probe()
                elif job["kind"] == "compare":
                    execute_run(conn, job["run_id"])
                elif job["kind"] == "export":
                    execute_export(conn, job["export_id"])
                else:
                    run_extraction(conn, job["document_id"])
        except Exception as exc:
            log.warning("Job %s failed on attempt %s (%s)", job["id"], job["attempts"], type(exc).__name__)
            if job["attempts"] == MAX_ATTEMPTS:
                mark_failed(conn, job)
            else:
                conn.execute(
                    """UPDATE job SET status = 'queued',
                       available_at = clock_timestamp() + %s * interval '1 second' WHERE id = %s""",
                    (job["attempts"], job["id"]),
                )
        else:
            conn.execute("UPDATE job SET status = 'succeeded' WHERE id = %s", (job["id"],))
        return True


def stop(_signal, _frame):
    raise SystemExit(0)


def main():
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGTERM, stop)
    READY.unlink(missing_ok=True)
    try:
        languages = subprocess.run(
            ["tesseract", "--list-langs"], check=True, capture_output=True, text=True, timeout=10,
        ).stdout.splitlines()
        if "eng" not in languages:
            raise RuntimeError("English OCR model is unavailable")
        try:
            warmup()
        except (OSError, EOFError) as exc:
            log.warning("Local layout warmup unavailable (%s)", type(exc).__name__)
        probe()
        READY.touch()
        log.info("Local extraction worker ready")
        while True:
            try:
                if process_one():
                    continue
            except psycopg.OperationalError as exc:
                log.warning("Job queue temporarily unavailable (%s)", type(exc).__name__)
            sleep(1)
    finally:
        READY.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
