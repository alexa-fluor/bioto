# Bioto, CPU-only, no GPU needed: literature, claim verification, leakage audit, setup wizard.
# Experiments run on Kaggle (see SETUP.md). NOT yet built/tested by the authors on a Docker host:
# if it fails, `./install.sh` is the supported route.
#
#   docker build -t bioto .
#   docker run --rm -it -p 8000:8000 -v "$PWD/workspace:/app/workspace" bioto setup --no-browser
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends jq git mmseqs2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN chmod +x bioto *.sh && python -m pytest -q tests
EXPOSE 8000
ENTRYPOINT ["./bioto"]
CMD ["help"]
