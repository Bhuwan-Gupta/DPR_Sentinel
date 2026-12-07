import json
import sys
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from sentinel.admin import issue_token, migrate, revoke_tokens
from sentinel.db import connect
from sentinel.worker import claim_job, process_one


def request(path, expected, *, token=None, body=None, method="GET"):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    req = Request("http://api:8000/api/v1" + path, data, headers, method=method)
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        assert response.code == expected, (path, expected, response.code)
        payload = response.read()
        return json.loads(payload) if payload else None


def create_probe(attempts=0):
    job_id = uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO job (id, kind, attempts) VALUES (%s, 'probe', %s)", (job_id, attempts))
    return job_id


def job_state(job_id):
    with connect() as conn:
        return conn.execute("SELECT status, attempts FROM job WHERE id = %s", (job_id,)).fetchone()


def fail_once():
    raise RuntimeError("Intentional synthetic retry case")


def check_abandoned_claim():
    for prior, outcome, attempts in ((0, "succeeded", 2), (2, "failed", 3)):
        probe_id = create_probe(prior)
        with connect() as conn:
            assert claim_job(conn)["id"] == probe_id
        assert job_state(probe_id) == {"status": "running", "attempts": prior + 1}
        assert not process_one()
        with connect() as conn:
            conn.execute("UPDATE job SET available_at = now() WHERE id = %s", (probe_id,))
        assert process_one()
        assert job_state(probe_id) == {"status": outcome, "attempts": attempts}


def foundation():
    migrate()
    request("/health", 200)
    request("/ready", 200)
    request("/auth/me", 401)
    user, reviewer_name = ("smoke-" + uuid4().hex for _ in range(2))
    try:
        owner, outsider = issue_token(user), issue_token(reviewer_name)
        reviewer = request("/auth/me", 200, token=outsider)
        request("/projects", 422, token=owner, body={"name": "invalid\x00name"}, method="POST")
        project = request("/projects", 201, token=owner, body={"name": "Synthetic M1 smoke"}, method="POST")
        url = "/projects/" + project["id"]
        request(url, 404, token=outsider)
        grant = url + "/members/" + reviewer["id"]
        for token, status in ((outsider, 404), (owner, 204), (owner, 204)):
            request(grant, status, token=token, body={"role": "reviewer"}, method="PUT")
        assert request(url, 200, token=outsider) == project
        revoke_tokens(user)
        request("/auth/me", 401, token=owner)
        with connect() as conn:
            conn.execute("UPDATE access_token SET expires_at = now() WHERE account_id = %s", (reviewer["id"],))
        request("/auth/me", 401, token=outsider)
    finally:
        revoke_tokens(user)
        revoke_tokens(reviewer_name)
    job_id = create_probe()
    assert process_one(fail_once)
    assert job_state(job_id) == {"status": "queued", "attempts": 1}
    sleep(1.2)
    assert process_one()
    assert job_state(job_id) == {"status": "succeeded", "attempts": 2}
    check_abandoned_claim()
    print("Migration, API auth, project isolation, membership, token expiry and revocation, retry and crash recovery passed")


def live_worker():
    job_id = create_probe()
    deadline = monotonic() + 20
    while monotonic() < deadline:
        if job_state(job_id) == {"status": "succeeded", "attempts": 1}:
            print("Compose worker processed a durable probe")
            return
        sleep(0.5)
    raise AssertionError(job_state(job_id))


def cold_api_probe():
    username = "smoke-cold-" + uuid4().hex
    token = issue_token(username)
    try:
        deadline = monotonic() + 35
        checks = 0
        while monotonic() < deadline:
            request("/ready", 200)
            assert request("/auth/me", 200, token=token)["username"] == username
            checks += 1
            sleep(0.3)
        print(f"Cold-start API probe passed {checks} readiness and authenticated-read checks")
    finally:
        revoke_tokens(username)


if __name__ == "__main__":
    {"foundation": foundation, "worker": live_worker, "cold": cold_api_probe}[sys.argv[1]]()
