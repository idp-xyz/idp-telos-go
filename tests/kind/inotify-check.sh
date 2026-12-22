#!/usr/bin/env bash
# Whether this host allows enough inotify instances for a kind cluster with the platform on it (tests/ACCEPTANCE.md): every node (systemd, kubelet, containerd) and every pod's processes open
# instances against the HOST's limit, 128 by default. When it is used up nothing says so: kube-proxy or a pod dies with "too many open files", a rollout does not end, a container's log stops.
#   bash tests/kind/inotify-check.sh      exit 0 enough (or not a Linux host, where the limit is that of Docker's own machine), 2 too few, with what to do
# It only reads. INOTIFY_LIMIT_FILE names another file (its test).
set -euo pipefail
WANT=512 FILE="${INOTIFY_LIMIT_FILE:-/proc/sys/fs/inotify/max_user_instances}"
[[ -r "$FILE" ]] || exit 0
HAVE="$(<"$FILE")"
(( HAVE >= WANT )) && exit 0
echo "BLOCKED: fs.inotify.max_user_instances is $HAVE on this host, and a kind cluster with the platform needs at least $WANT (it fails later as \"too many open files\", in another place each time). Raise it, as root:
  sysctl -w fs.inotify.max_user_instances=8192 fs.inotify.max_user_watches=1048576      (and in /etc/sysctl.d/ to keep it across restarts)" >&2
exit 2
