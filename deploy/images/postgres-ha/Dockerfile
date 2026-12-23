# The PostgreSQL image of the HA cluster (deploy/kubernetes/ha-postgres): the CloudNativePG operand image, PostgreSQL 17 on
# Debian 13, with pgvector (idp-cmi D38: semantic search runs in the database). CloudNativePG starts and manages the server
# itself (no docker-entrypoint, no gosu); the image only has to carry the binaries and the extension. No backup tool: WAL
# archiving, base backups and recovery run in the Barman Cloud plugin's sidecar, which brings its own barman-cloud
# (deploy/kubernetes/ha-postgres/pitr.yaml).
# Build: deploy/images/postgres-ha/build.sh
FROM ghcr.io/idp-xyz/mirror:ghcr.io__cloudnative-pg__postgresql__17.11-standard-trixie
USER root
# The base image carries pgvector, and it stays at the version the platform is tested with: the one of the platform's own PostgreSQL
# (its tag in releases/mirror-images.yaml, 0.8.7-pg17; tools/tests/test_ha.py compares the two). The package
# repository moves on by itself (it went to 1.0.0 in December 2026), so the package is held and never installed here.
# Everything else is upgraded: the base is pinned by digest, and the fixes published since are what keeps the vulnerability scan clean.
# The last step fails the build when the pgvector in the image is another one, or none.
ARG PGVECTOR_VERSION=0.8.7
RUN apt-get update \
 && apt-mark hold postgresql-17-pgvector \
 && apt-get -y upgrade \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && have="$(dpkg-query -W -f '${Version}' postgresql-17-pgvector || true)" \
 && if [ "${have%%-*}" != "$PGVECTOR_VERSION" ]; then \
      echo "FAIL: the image has pgvector ${have:-(none)}, expected $PGVECTOR_VERSION (the version the platform is tested with)" >&2; exit 1; \
    fi
USER 26:26
