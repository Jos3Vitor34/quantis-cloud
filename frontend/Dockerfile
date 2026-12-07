FROM node:24-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# Vite inlines the API origin at build time (cd.yml passes it). Left unset when the argument is
# absent or empty, so the bundle keeps its default.
ARG VITE_API_BASE_URL
# The public site address, for absolute Open Graph URLs; without it the tags are left out.
ARG VITE_SITE_URL
RUN if [ -z "$VITE_API_BASE_URL" ]; then unset VITE_API_BASE_URL; fi; \
    if [ -z "$VITE_SITE_URL" ]; then unset VITE_SITE_URL; fi; \
    npm run build \
    && node scripts/nginxConf.ts nginx.conf.template /app/nginx.conf

FROM nginxinc/nginx-unprivileged:1.31-alpine

# The CSP's connect-src names the same API origin the bundle was built with.
COPY --from=build /app/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

# Cloud Run serves on 8080.
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
