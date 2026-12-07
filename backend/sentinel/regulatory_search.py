"""Rebuildable local similarity projection. PostgreSQL controls scope and citations."""

from collections import Counter
from hashlib import blake2s
from http.client import HTTPConnection, HTTPException
import json
import math
import os
import re

COLLECTION = "/collections/sentinel_regulatory_terms_v1"
MAX_CANDIDATES = 1000


def terms(text):
    counts = Counter(int.from_bytes(blake2s(word.encode(), digest_size=4).digest(), "big")
                     for word in re.findall(r"[^\W_]+", text.casefold()))
    indexes = sorted(counts)
    length = math.sqrt(sum(count ** 2 for count in counts.values()))
    return {"indices": indexes, "values": [counts[i] / length for i in indexes]}


def local_request(method, path, payload=None):
    # Direct Compose DNS connection bypasses external proxies and does not follow redirects.
    conn = HTTPConnection("qdrant", 6333, timeout=3)
    try:
        conn.request(method, path, json.dumps(payload) if payload is not None else None,
                     {"Content-Type": "application/json", "api-key": os.environ["QDRANT_API_KEY"]})
        response = conn.getresponse()
        return response.status, json.loads(response.read(2_000_000))
    finally:
        conn.close()


def similarity(project, query, clauses):
    vector = terms(query)
    if not vector["indices"] or not clauses:
        return [], "complete"
    try:
        status, _ = local_request("GET", COLLECTION)
        if status == 404:
            local_request("PUT", COLLECTION, {"vectors": {}, "sparse_vectors": {"terms": {}}})
            status, _ = local_request("GET", COLLECTION)
        if status != 200:
            return [], "unavailable"
        points = []
        for c in clauses[:MAX_CANDIDATES]:
            embedding = terms(f'{c["label"]} {c["applicability"]} {c["raw_text"]}')
            if embedding["indices"]:
                points.append({"id": str(c["id"]), "vector": {"terms": embedding},
                               "payload": {"project": str(project), "edition": str(c["edition_id"]),
                                           "sha256": c["source_sha256"], "model": "lexical-terms-v1"}})
        if not points:
            return [], "complete"
        status, _ = local_request("PUT", f"{COLLECTION}/points?wait=true", {"points": points})
        if status != 200:
            return [], "unavailable"
        status, response = local_request("POST", f"{COLLECTION}/points/query", {
            "using": "terms", "query": vector, "limit": len(points),
            "filter": {"must": [{"key": "project", "match": {"value": str(project)}},
                                {"has_id": [p["id"] for p in points]}]},
        })
        if status != 200:
            return [], "unavailable"
        ranked = [p["id"] for p in response["result"]["points"] if p["score"] > 0]
        return ranked, "bounded" if len(clauses) > MAX_CANDIDATES else "complete"
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        return [], "unavailable"
