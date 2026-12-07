from hashlib import scrypt, sha256
from hmac import compare_digest
import os
from secrets import token_bytes, token_urlsafe
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .db import connect

SESSION_COOKIE = "dpr_session"
SESSION_MAX_AGE = 60 * 60 * 12
PASSWORD_SCRYPT_N = 1 << 14
PASSWORD_SCRYPT_R = 8
PASSWORD_SCRYPT_P = 1
PASSWORD_HASH_LENGTH = 32
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> tuple[bytes, bytes]:
    salt = token_bytes(16)
    digest = scrypt(password.encode("utf-8"), salt=salt, n=PASSWORD_SCRYPT_N,
                    r=PASSWORD_SCRYPT_R, p=PASSWORD_SCRYPT_P, dklen=PASSWORD_HASH_LENGTH)
    return salt, digest


def verify_password(password: str, salt: bytes, expected: bytes) -> bool:
    actual = scrypt(password.encode("utf-8"), salt=salt, n=PASSWORD_SCRYPT_N,
                    r=PASSWORD_SCRYPT_R, p=PASSWORD_SCRYPT_P, dklen=PASSWORD_HASH_LENGTH)
    return compare_digest(actual, expected)


def issue_browser_session(conn, account_id, response: Response) -> None:
    raw = token_urlsafe(32)
    digest = sha256(raw.encode("ascii")).digest()
    conn.execute(
        "INSERT INTO browser_session(digest,account_id,expires_at) VALUES (%s,%s,now()+interval '12 hours')",
        (digest, account_id),
    )
    response.set_cookie(
        SESSION_COOKIE,
        raw,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=os.getenv("SENTINEL_COOKIE_SECURE", "false").casefold() == "true",
        samesite="strict",
        path="/api/v1",
    )


def revoke_browser_session(conn, request: Request) -> None:
    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        conn.execute(
            "UPDATE browser_session SET revoked_at=now() WHERE digest=%s AND revoked_at IS NULL",
            (sha256(raw.encode("ascii")).digest(),),
        )


def current_account(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
):
    if session_token:
        digest = sha256(session_token.encode("ascii", errors="ignore")).digest()
        with connect() as conn:
            account = conn.execute(
                """SELECT a.id,a.username FROM account a JOIN browser_session s ON s.account_id=a.id
                   WHERE s.digest=%s AND s.revoked_at IS NULL AND s.expires_at>now()""",
                (digest,),
            ).fetchone()
        if account:
            return account
    if credentials is not None:
        digest = sha256(credentials.credentials.encode()).digest()
        with connect() as conn:
            account = conn.execute(
                """SELECT a.id,a.username FROM account a JOIN access_token t ON t.account_id=a.id
                   WHERE t.digest=%s AND t.revoked_at IS NULL AND t.expires_at>now()""",
                (digest,),
            ).fetchone()
        if account:
            return account
    raise HTTPException(401, "Valid session or bearer credential required", headers={"WWW-Authenticate": "Bearer"})


Account = Annotated[dict, Depends(current_account)]
