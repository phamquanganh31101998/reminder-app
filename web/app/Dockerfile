# syntax=docker/dockerfile:1
#
# PWA người dùng. Giống hệt web admin: stage 1 build React ra file tĩnh, stage 2 nginx phục vụ
# và chuyển tiếp /api/* sang backend. Image cuối không có Node, chỉ có nginx + vài trăm KB file.

# File tĩnh giống nhau trên mọi kiến trúc → build trên kiến trúc của máy build
# ($BUILDPLATFORM) cho nhanh, kể cả khi đang build image arm64 trên máy amd64 hay ngược lại.
FROM --platform=$BUILDPLATFORM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY . .
RUN npm run build

# nginx-unprivileged: chạy bằng user thường, nghe cổng 8080 thay vì 80.
FROM nginxinc/nginx-unprivileged:1.31-alpine AS runtime
# Image nền ra bản mới chậm hơn bản vá của Alpine, nên tự cập nhật gói lúc build.
# CI build stage này không dùng cache (no-cache-filters), nếu không sẽ giữ mãi bản vá cũ.
USER root
RUN apk upgrade --no-cache
USER 101
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
