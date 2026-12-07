FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package*.json .
RUN npm ci
COPY index.html vite.config.ts tsconfig.json stage-pdf-assets.mjs ./
COPY src ./src
RUN npm run typecheck && npm run build
FROM caddy:2.11.9-alpine
ENV XDG_DATA_HOME=/tmp XDG_CONFIG_HOME=/tmp
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
USER 65534:65534
