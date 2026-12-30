FROM node:24-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY backend backend
COPY --from=web /src/backend/kharcha/static backend/kharcha/static
RUN pip install --no-cache-dir . \
    && useradd --create-home kharcha \
    && install -d -o kharcha /data
USER kharcha
ENV KHARCHA_DB=/data/kharcha.db
VOLUME /data
EXPOSE 8000
CMD ["kharcha", "serve", "--host", "0.0.0.0"]
