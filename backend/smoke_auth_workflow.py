"""End-to-end browser-auth, project-role, and officer-review smoke on an isolated DB."""
from secrets import token_urlsafe
from http.cookiejar import CookieJar
import json
import os
import socket
import threading
import time
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
import uvicorn

TEST_DB = "sentinel_auth_workflow_test"
PASSWORD = token_urlsafe(32)
BASE = None


class Browser:
    def __init__(self):
        self.jar = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.jar))

    def request(self, method, path, payload=None, *, origin=True):
        headers = {}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = BASE
        request = Request(BASE + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=10) as response:
                body = response.read()
                return response.status, json.loads(body) if body else None, response.headers
        except HTTPError as exc:
            body = exc.read()
            return exc.code, json.loads(body) if body else None, exc.headers


def expect(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected HTTP {expected}, got {actual}")


def check_existing_identity(project_id, owner_id):
    """Exercise membership provisioning against a token-only identity from another project."""
    from fastapi import HTTPException
    from sentinel.auth_api import ProjectMemberGrant, grant_project_member

    legacy_id, other_project = uuid4(), uuid4()
    username = f"legacy-{legacy_id.hex}"
    with psycopg.connect() as conn:
        conn.execute("INSERT INTO account(id,username) VALUES (%s,%s)", (legacy_id, username))
        conn.execute("INSERT INTO project(id,name) VALUES (%s,'Synthetic legacy project')", (other_project,))
        conn.execute("INSERT INTO project_member VALUES (%s,%s,'owner')", (other_project, legacy_id))
    grant = ProjectMemberGrant(username=username, role="analyst", reason="Synthetic role check")
    actor = {"id": owner_id}
    try:
        grant_project_member(project_id, grant.model_copy(update={"password": PASSWORD}), actor)
    except HTTPException as exc:
        expect(exc.status_code, 409, "existing identity cannot receive an initial password")
    else:
        raise AssertionError("Expected credential provisioning to be rejected")
    with psycopg.connect() as conn:
        assert conn.execute("SELECT role FROM project_member WHERE account_id=%s", (legacy_id,)).fetchall() == [("owner",)]
        assert not conn.execute("SELECT 1 FROM account_password WHERE account_id=%s", (legacy_id,)).fetchone()
    assert grant_project_member(project_id, grant, actor)["roles"] == ["analyst"]
    with psycopg.connect() as conn:
        assert not conn.execute("SELECT 1 FROM account_password WHERE account_id=%s", (legacy_id,)).fetchone()


def create_test_db():
    with psycopg.connect(dbname="sentinel", autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TEST_DB,)).fetchone()
        if exists:
            raise RuntimeError(f"Refusing to reuse or delete pre-existing test database {TEST_DB}")
        conn.execute(f'CREATE DATABASE "{TEST_DB}"')


def drop_test_db():
    with psycopg.connect(dbname="sentinel", autocommit=True) as conn:
        conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s AND pid<>pg_backend_pid()", (TEST_DB,))
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TEST_DB,)).fetchone()
        if exists:
            conn.execute(f'DROP DATABASE "{TEST_DB}"')


def main():
    global BASE
    create_test_db()
    original_db = os.environ.get("PGDATABASE", "sentinel")
    server = None
    thread = None
    try:
        os.environ["PGDATABASE"] = TEST_DB
        from sentinel.admin import migrate
        migrate()
        from sentinel.api import app

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        BASE = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical", access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.time() + 15
        while not server.started and time.time() < deadline:
            time.sleep(0.1)
        if not server.started:
            raise RuntimeError("Test API did not start")

        owner = Browser()
        expect(owner.request("GET", "/api/v1/auth/setup-status")[0], 200, "setup status")
        status, setup, headers = owner.request("POST", "/api/v1/auth/setup", {
            "username": "auth-smoke-owner", "password": PASSWORD, "confirm_password": PASSWORD,
        })
        expect(status, 201, "first-run setup")
        cookie_header = headers.get("Set-Cookie", "")
        assert "HttpOnly" in cookie_header and "SameSite=strict" in cookie_header, cookie_header
        expect(owner.request("GET", "/api/v1/auth/me")[0], 200, "session restores account")
        expect(owner.request("GET", "/api/v1/auth/setup-status")[1]["setup_required"], False, "setup closes")

        status, project, _ = owner.request("POST", "/api/v1/projects", {"name": "Auth workflow fixture"})
        expect(status, 201, "create project")
        project_id = project["id"]
        expect(owner.request("GET", "/api/v1/projects")[1][0]["roles"], ["owner"], "project picker roles")
        expect(owner.request("POST", "/api/v1/projects", {"name": "CSRF rejection"}, origin=False)[0], 403, "missing Origin rejected on cookie mutation")

        member_browsers = {}
        for role in ("analyst", "reviewer", "regulatory_curator"):
            username = f"auth-smoke-{role}"
            status, granted, _ = owner.request("POST", f"/api/v1/projects/{project_id}/members", {
                "username": username, "password": PASSWORD, "role": role, "reason": f"Synthetic {role} workflow test",
            })
            expect(status, 201, f"grant {role}")
            assert role in granted["roles"]
            browser = Browser()
            expect(browser.request("POST", "/api/v1/auth/login", {"username": username, "password": PASSWORD})[0], 200, f"{role} login")
            assert role in browser.request("GET", "/api/v1/projects")[1][0]["roles"]
            member_browsers[role] = browser

        members = owner.request("GET", f"/api/v1/projects/{project_id}/members")[1]
        assert {member["username"] for member in members} == {
            "auth-smoke-owner", "auth-smoke-analyst", "auth-smoke-reviewer", "auth-smoke-regulatory_curator",
        }
        expect(owner.request("DELETE", f"/api/v1/projects/{project_id}/members/{setup['id']}/roles/owner", {"reason": "test"})[0], 409, "last owner protection")
        expect(member_browsers["analyst"].request("GET", f"/api/v1/projects/{project_id}/members")[0], 404, "member list is owner-only")
        check_existing_identity(project_id, setup["id"])

        analyst = member_browsers["analyst"]
        reviewer = member_browsers["reviewer"]
        status, revision, _ = analyst.request("POST", f"/api/v1/projects/{project_id}/revisions", {
            "label": "Synthetic auth/review fixture", "parent_revision_id": None,
        })
        expect(status, 201, "analyst creates revision")
        expect(reviewer.request("POST", f"/api/v1/projects/{project_id}/revisions", {
            "label": "Forbidden reviewer revision", "parent_revision_id": None,
        })[0], 404, "reviewer cannot submit revision")
        revision_id, run_id = UUID(revision["id"]), uuid4()
        observation_ids = [uuid4(), uuid4(), uuid4()]
        with psycopg.connect() as conn:
            conn.execute("UPDATE revision SET sealed_at=now(),manifest_sha256=%s,parser_version=%s WHERE id=%s",
                         ("a" * 64, "auth-smoke", revision_id))
            conn.execute("INSERT INTO comparison_approval(project_id,rule_pack_version,reviewer_id,reason) VALUES (%s,%s,%s,%s)",
                         (project_id, "auth-smoke-pack", setup["id"], "Synthetic integration fixture only"))
            conn.execute(
                """INSERT INTO analysis_run(id,project_id,revision_id,request_key,rule_pack_version,corpus_version,
                   manifest_sha256,parser_version,coverage,counts,errors,status,completed_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'completed',now())""",
                (run_id, project_id, revision_id, "auth-smoke", "auth-smoke-pack", "auth-smoke-corpus",
                 "a" * 64, "auth-smoke", Jsonb({}), Jsonb({}), Jsonb([])),
            )
            for index, observation_id in enumerate(observation_ids, 1):
                finding = {"issue_key": f"auth-smoke-{index}", "title": f"Synthetic finding {index}",
                           "deficiency": "Fixture only; no engineering claim", "severity": "Major",
                           "evidence_ids": [], "compared_facts": []}
                conn.execute("INSERT INTO observation(id,revision_id,run_id,issue_key,finding) VALUES (%s,%s,%s,%s,%s)",
                             (observation_id, revision_id, run_id, f"auth-smoke-{index}", Jsonb(finding)))

        queue_probe = analyst.request("GET", f"/api/v1/projects/{project_id}/review-queue")
        if queue_probe[0] != 200:
            print("Review queue diagnostic:", queue_probe[0], queue_probe[1])
        expect(queue_probe[0], 200, "member can view queue")
        queue = reviewer.request("GET", f"/api/v1/projects/{project_id}/review-queue")[1]
        assert queue["total"] == 3 and {row["id"] for row in queue["items"]} == {str(item) for item in observation_ids}
        expect(analyst.request("POST", f"/api/v1/observations/{observation_ids[0]}/reviews", {
            "decision": "confirm", "reason": "Unauthorized role", "expected_version": 1,
        })[0], 404, "analyst cannot adjudicate")
        expect(member_browsers["regulatory_curator"].request("POST", f"/api/v1/observations/{observation_ids[0]}/reviews", {
            "decision": "confirm", "reason": "Unauthorized role", "expected_version": 1,
        })[0], 404, "curator cannot adjudicate")

        decisions = [
            ("confirm", {"decision": "confirm", "reason": "Confirmed synthetic finding", "expected_version": 1}),
            ("amend", {"decision": "amend", "reason": "Amended synthetic finding", "expected_version": 1, "amendments": {"note": "Fixture amendment"}}),
            ("dismiss", {"decision": "dismiss", "reason": "Dismissed synthetic finding", "expected_version": 1}),
        ]
        for observation_id, (decision, payload) in zip(observation_ids, decisions):
            expect(reviewer.request("POST", f"/api/v1/observations/{observation_id}/reviews", payload)[0], 201, f"reviewer {decision}")
            detail = reviewer.request("GET", f"/api/v1/observations/{observation_id}")[1]
            event = detail["reviews"][0]
            assert event["reason"] == payload["reason"] and event["reviewer_username"] == "auth-smoke-reviewer"
            assert event["decision"] == decision and detail["current_version"] == 2
        assert reviewer.request("GET", f"/api/v1/projects/{project_id}/review-queue")[1]["total"] == 0

        # Five failed attempts are rejected; the following attempt is throttled.
        for _ in range(5):
            expect(Browser().request("POST", "/api/v1/auth/login", {"username": "unknown-auth-smoke", "password": PASSWORD})[0], 401, "invalid login")
        expect(Browser().request("POST", "/api/v1/auth/login", {"username": "unknown-auth-smoke", "password": PASSWORD})[0], 429, "login throttling")
        expect(owner.request("POST", "/api/v1/auth/logout")[0], 204, "logout")
        expect(owner.request("GET", "/api/v1/auth/me")[0], 401, "revoked session rejected")
        expect(owner.request("POST", "/api/v1/auth/login", {"username": "auth-smoke-owner", "password": PASSWORD})[0], 200, "re-login")

        with psycopg.connect() as conn:
            audit_count = conn.execute("SELECT count(*) AS n FROM project_membership_event WHERE project_id=%s", (project_id,)).fetchone()[0]
            assert audit_count == 3
        immutable_updates = [
            ("UPDATE review_event SET reason='tampered' WHERE observation_id=%s", (observation_ids[0],)),
            ("UPDATE project_membership_event SET reason='tampered' WHERE id=(SELECT id FROM project_membership_event WHERE project_id=%s LIMIT 1)", (project_id,)),
        ]
        for statement, params in immutable_updates:
            try:
                with psycopg.connect() as conn:
                    conn.execute(statement, params)
            except psycopg.errors.RaiseException:
                pass
            else:
                raise AssertionError("An append-only audit trigger accepted an update")
        print("PASS: isolated first-run setup, HttpOnly session/login/logout, project picker, owner-only member management, analyst/reviewer/curator role boundaries, persistent login throttle, project-wide pending queue, Confirm/Amend/Dismiss reasons, readable reviewer history, and append-only audit triggers.")
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        os.environ["PGDATABASE"] = original_db
        drop_test_db()


if __name__ == "__main__":
    main()
