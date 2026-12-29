# Stage 1: Build React + Vite static assets (no secrets baked into bundle)
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Production container builds must supply the backend Cloud Run URL explicitly.
ARG VITE_API_BASE_URL
ARG VITE_FIREBASE_API_KEY
ARG VITE_FIREBASE_AUTH_DOMAIN
ARG VITE_FIREBASE_PROJECT_ID
ARG VITE_FIREBASE_APP_ID
RUN case "$VITE_API_BASE_URL" in \
      http://*|https://*) ;; \
      *) echo "ERROR: VITE_API_BASE_URL build-arg must be an explicit http:// or https:// backend URL (got '$VITE_API_BASE_URL')." >&2; exit 1 ;; \
    esac && \
    test -n "$VITE_FIREBASE_API_KEY" && \
    test -n "$VITE_FIREBASE_AUTH_DOMAIN" && \
    test -n "$VITE_FIREBASE_PROJECT_ID" && \
    test -n "$VITE_FIREBASE_APP_ID" || \
    { echo "ERROR: Firebase web configuration build-args are required for production." >&2; exit 1; }
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_FIREBASE_API_KEY=${VITE_FIREBASE_API_KEY} \
    VITE_FIREBASE_AUTH_DOMAIN=${VITE_FIREBASE_AUTH_DOMAIN} \
    VITE_FIREBASE_PROJECT_ID=${VITE_FIREBASE_PROJECT_ID} \
    VITE_FIREBASE_APP_ID=${VITE_FIREBASE_APP_ID}

RUN npm run build

# Stage 2: Serve static SPA with Nginx listening on Cloud Run's $PORT
FROM nginx:1.27-alpine

ENV PORT=8080 \
    NGINX_ENVSUBST_FILTER=PORT

COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
