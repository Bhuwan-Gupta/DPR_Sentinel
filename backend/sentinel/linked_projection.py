"""Local Neo4j read model. Only authorized PostgreSQL IDs can enter a response."""

from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os

READ = """MATCH (:SentinelM5Revision {id:$revision, generation:$generation})-[:CONTAINS]->(n)
          WHERE n.id IN $visible
          OPTIONAL MATCH (n)-[e:SENTINEL_M5_LINK]->(target)
          WHERE target.id IN $visible
          RETURN n.id, collect(e.id)"""


def transact(statements):
    password = os.environ["NEO4J_PASSWORD"]
    authorization = b64encode(f"neo4j:{password}".encode()).decode("ascii")
    conn = HTTPConnection("neo4j", 7474, timeout=8)
    try:
        conn.request("POST", "/db/neo4j/tx/commit", json.dumps({"statements": [
            {"statement": query, "parameters": params} for query, params in statements
        ]}), {"Authorization": f"Basic {authorization}", "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Neo4j transaction unavailable")
        result = json.loads(response.read(2_000_000))
        if result["errors"]:
            raise ValueError("Neo4j transaction failed")
        return result["results"]
    finally:
        conn.close()


@lru_cache(maxsize=1)
def ensure_schema():
    transact([
        ("""CREATE CONSTRAINT sentinel_m5_revision IF NOT EXISTS
            FOR (r:SentinelM5Revision) REQUIRE r.id IS UNIQUE""", {}),
        ("""CREATE CONSTRAINT sentinel_m5_node IF NOT EXISTS
            FOR (n:SentinelM5Node) REQUIRE n.scoped_id IS UNIQUE""", {}),
    ])


def project(revision, nodes, edges, visible_nodes):
    """Read the requested neighborhood, replacing the projection if its inputs changed."""
    node_rows = [{k: n.get(k) for k in ("id", "kind", "evidence_id")} for n in nodes.values()]
    edge_rows = [{k: e.get(k) for k in ("id", "source", "target", "status", "evidence_id")} for e in edges.values()]
    generation = sha256(json.dumps(
        [sorted(node_rows, key=lambda row: row["id"]), sorted(edge_rows, key=lambda row: row["id"])],
        sort_keys=True,
    ).encode()).hexdigest()
    scope = {"revision": str(revision), "generation": generation, "visible": sorted(visible_nodes)}
    expected_edges = {i for i, e in edges.items() if {e["source"], e["target"]} <= visible_nodes}

    def valid(result):
        node_ids = {row["row"][0] for row in result["data"]}
        edge_ids = {i for row in result["data"] for i in row["row"][1]}
        return node_ids == visible_nodes and edge_ids == expected_edges

    try:
        ensure_schema()
        if valid(transact([(READ, scope)])[0]):
            return visible_nodes, expected_edges
        result = transact([
            ("""MERGE (r:SentinelM5Revision {id:$revision})
                SET r.generation = $generation
                WITH r OPTIONAL MATCH (r)-[:CONTAINS]->(n:SentinelM5Node)
                DETACH DELETE n""", scope),
            ("""MATCH (r:SentinelM5Revision {id:$revision})
                UNWIND $nodes AS row
                CREATE (r)-[:CONTAINS]->(:SentinelM5Node {scoped_id:$revision + '/' + row.id,
                    id:row.id, kind:row.kind, evidence_id:row.evidence_id})""", scope | {"nodes": node_rows}),
            ("""UNWIND $edges AS row
                MATCH (a:SentinelM5Node {scoped_id:$revision + '/' + row.source}),
                      (b:SentinelM5Node {scoped_id:$revision + '/' + row.target})
                CREATE (a)-[:SENTINEL_M5_LINK {id:row.id, status:row.status,
                    evidence_id:row.evidence_id}]->(b)""", scope | {"edges": edge_rows}),
            (READ, scope),
        ])[-1]
        if valid(result):
            return visible_nodes, expected_edges
    except (OSError, HTTPException, ValueError, KeyError, TypeError, IndexError):
        pass
    return None
