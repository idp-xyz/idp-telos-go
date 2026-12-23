#!/usr/bin/env bash
# Whether the object store a run is about to make (tests/kind/s3-target.sh, which first removes the container of that name with its data) is this cluster's own: two clusters on one machine
# share Docker's names and the kind network's gateway, so a name or a port left at its default is the other cluster's store. It only reads.
#   bash tests/kind/s3-owner.sh CLUSTER NAME ADDRESS PORT      exit 0 free or this cluster's, 2 another's (BLOCKED, with both names)
# A store carries its cluster in the label idp.kind.cluster. One without it is from before the label: under a default name it is the cluster "kind"'s, under another name it was named by hand.
set -euo pipefail
[[ $# == 4 ]] || { echo "usage: $0 CLUSTER NAME ADDRESS PORT" >&2; exit 2; }
CLUSTER="$1" NAME="$2" ADDR="$3" PORT="$4"
HINT="name this run's own (full.sh: KIND_BACKUP_TARGET, KIND_BACKUP_PORT, KIND_KB_S3_NAME, KIND_KB_S3_PORT)"
RUNNING="$(docker ps --format '{{.Names}}|{{.Ports}}')" || { echo "BLOCKED: docker does not say which containers run" >&2; exit 2; }
while IFS='|' read -r other ports; do
  [[ -n "$other" && "$other" != "$NAME" ]] || continue
  IFS=',' read -ra entries <<< "$ports"
  for e in "${entries[@]}"; do   # 172.31.0.1:19000->9000/tcp, 0.0.0.0:8000-8010->8000-8010/tcp, [::]:80->80/tcp
    [[ "${e# }" =~ ^(.*):([0-9]+)(-([0-9]+))?-\>.*/tcp$ ]] || continue
    host="${BASH_REMATCH[1]}" from="${BASH_REMATCH[2]}" to="${BASH_REMATCH[4]:-${BASH_REMATCH[2]}}"
    if [[ "$host" == "$ADDR" || "$host" == 0.0.0.0 ]] && (( from <= PORT && PORT <= to )); then
      echo "BLOCKED: $ADDR:$PORT, where the store $NAME of the cluster $CLUSTER would listen, is published by the container $other: $HINT" >&2; exit 2
    fi
  done
done <<< "$RUNNING"
if OWNER="$(docker container inspect -f '{{index .Config.Labels "idp.kind.cluster"}}' "$NAME" 2>/dev/null)"; then
  if [[ -z "$OWNER" ]]; then case "$NAME" in idp-kind-backup-target|idp-kind-knowledge-originals) OWNER=kind;; *) OWNER="$CLUSTER";; esac; fi
  [[ "$OWNER" == "$CLUSTER" ]] || { echo "BLOCKED: the container $NAME is the store of the cluster $OWNER, and a run on $CLUSTER would remove it with its data: $HINT; if $OWNER is gone, docker rm -f $NAME" >&2; exit 2; }
fi
