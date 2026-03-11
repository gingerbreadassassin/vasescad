FROM docker.io/openscad/openscad:dev

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-yaml python3-matplotlib \
    && rm -rf /var/lib/apt/lists/*

COPY generate_vase.py /app/generate_vase.py

WORKDIR /work
ENTRYPOINT ["python3", "/app/generate_vase.py"]
