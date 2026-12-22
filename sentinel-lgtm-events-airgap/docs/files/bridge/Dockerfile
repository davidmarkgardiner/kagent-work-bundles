ARG NODE_BASE
FROM ${NODE_BASE}
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund && npm cache clean --force
COPY events.mjs dispatch.mjs ./
RUN chmod 0555 dispatch.mjs
USER 1000:1000
ENTRYPOINT ["node", "events.mjs"]
