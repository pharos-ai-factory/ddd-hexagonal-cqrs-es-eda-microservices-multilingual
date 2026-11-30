FROM node:24-alpine AS build
RUN npm install --global --ignore-scripts pnpm@10.34.5
WORKDIR /repo
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml tsconfig.strict.json ./
COPY services/engagement/package.json services/engagement/package.json
COPY services/web/package.json services/web/package.json
RUN pnpm install --frozen-lockfile
COPY services/web services/web
ARG CAFE_WEB_COVERAGE=0
RUN pnpm --filter @cafe/web build \
    && mkdir -p /browser-source-maps \
    && if [ "$CAFE_WEB_COVERAGE" = 1 ]; then \
       cd /repo/services/web/out \
       && find . -type f -name '*.map' -exec sh -ec \
          'for map do target="/browser-source-maps/$map"; mkdir -p "$(dirname "$target")"; mv "$map" "$target"; done' sh {} +; \
    fi

FROM scratch AS browser-coverage-maps
COPY --from=build /browser-source-maps/ /

FROM nginxinc/nginx-unprivileged:1.28-alpine
COPY --from=build /repo/services/web/out /usr/share/nginx/html
COPY devops/ingress/default.conf /etc/nginx/conf.d/default.conf
USER 101:101
