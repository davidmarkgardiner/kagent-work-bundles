# The lab GitLab MCP server image (docs/REAL-TOOLS.md, docs/PROVENANCE.md). Built locally by
# scripts/real-tools/gitlab-image/build.sh and loaded into the kind node; never pushed anywhere.
# Base: the official Node.js image, pinned by digest. Server: @zereight/mcp-gitlab 3.0.0 from the npm registry, every
# package (the server and its 149 dependencies) fixed by version and sha512 integrity in package-lock.json; npm ci
# refuses a tarball whose checksum differs. --ignore-scripts: no install-time code runs (the package ships its build).
FROM docker.io/library/node:22.21.1-alpine3.23@sha256:0340fa682d72068edf603c305bfbc10e23219fb0e40df58d9ea4d6f33a9798bf AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund \
 && test "$(node -p "require('./node_modules/@zereight/mcp-gitlab/package.json').version")" = 3.0.0

FROM docker.io/library/node:22.21.1-alpine3.23@sha256:0340fa682d72068edf603c305bfbc10e23219fb0e40df58d9ea4d6f33a9798bf
WORKDIR /app
COPY --from=build /app/node_modules /app/node_modules
ENV NODE_ENV=production HOME=/tmp
USER 65532:65532
EXPOSE 3002
ENTRYPOINT ["node", "/app/node_modules/@zereight/mcp-gitlab/build/index.js"]
