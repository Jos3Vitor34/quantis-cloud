FROM node:24-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# Vite inlines the API origin at build time (cd.yml passes it). Left unset when the argument is
# absent or empty, so the bundle keeps its default.
ARG VITE_API_BASE_URL
RUN if [ -z "$VITE_API_BASE_URL" ]; then unset VITE_API_BASE_URL; fi; npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

# Cloud Run serves on 8080.
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
