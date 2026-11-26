#!/usr/bin/env bash
# Optional schema migration; run once per snapshot, never from a GET endpoint.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
docker compose exec -T iyp cypher-shell <<'CYPHER'
CREATE RANGE INDEX smartix_rank_position IF NOT EXISTS FOR ()-[r:RANK]-() ON (r.rank);
CREATE RANGE INDEX smartix_ranking_name IF NOT EXISTS FOR (r:Ranking) ON (r.name);
CREATE RANGE INDEX smartix_hostname_name IF NOT EXISTS FOR (h:HostName) ON (h.name);
CALL db.awaitIndexes(300);
SHOW INDEXES YIELD name, state RETURN name, state;
CYPHER
