FROM docker.io/openscad/openscad:dev

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-yaml python3-matplotlib \
    && rm -rf /var/lib/apt/lists/*

COPY vasescad/ /app/vasescad/

WORKDIR /work
ENTRYPOINT ["python3", "-m", "vasescad"]
