FROM node:24-alpine AS build
RUN npm install --global --ignore-scripts pnpm@10.34.5
WORKDIR /repo
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml tsconfig.strict.json ./
COPY services/engagement/package.json services/engagement/package.json
COPY services/web/package.json services/web/package.json
RUN pnpm install --frozen-lockfile
COPY services/engagement services/engagement
ARG CAFE_ENGAGEMENT_COVERAGE=0
RUN set --; \
    if [ "$CAFE_ENGAGEMENT_COVERAGE" = '1' ]; then set -- --inlineSourceMap --inlineSources; fi; \
    pnpm --filter @cafe/engagement build "$@"
USER node
WORKDIR /repo/services/engagement
CMD ["node", "dist/apps/service.js"]
