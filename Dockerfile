# syntax=docker/dockerfile:1

# --- Étape 1 : dépendances d'exécution dans un environnement isolé
FROM python:3.14-slim AS builder

ENV POETRY_VIRTUALENVS_CREATE=false \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /venv
ENV PATH="/venv/bin:$PATH"
RUN pip install "poetry>=2.0,<3.0"

WORKDIR /app
COPY pyproject.toml poetry.lock ./

# Seulement les dépendances d'exécution : ni le projet, ni les outils de dev.
RUN poetry install --only main --no-root


# --- Étape 2 : image d'exécution, minimale et non privilégiée
FROM python:3.14-slim AS runtime

# libglib2.0-0 : requis par OpenCV (photo webcam) si un client tourne ici.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN useradd --create-home --uid 10001 pras

WORKDIR /app
COPY --from=builder /venv /venv
COPY . .

# Dossiers persistés, possédés par l'utilisateur non privilégié : un volume
# nommé hérite de ce propriétaire lors de sa première création.
RUN mkdir -p /app/certificates /app/storage /app/server/logs \
    && chmod +x docker/entrypoint.sh \
    && chown -R pras:pras /app

USER pras

# Interface web (le port du serveur d'agents est publié par docker compose).
EXPOSE 8765

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["python", "-m", "server.main"]
