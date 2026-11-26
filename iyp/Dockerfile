ARG NEO4J_IMAGE=neo4j:5.26.28
FROM ${NEO4J_IMAGE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3 curl tini \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/latest_dump.py iyp/supervisor.py /opt/smartix/
ENV IYP_STORAGE_DIR=/iyp IYP_DUMPS_DIR=/iyp/dumps
ENTRYPOINT ["tini", "-g", "--", "python3", "/opt/smartix/supervisor.py"]
