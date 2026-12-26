# 대시보드 이미지: 빌드(node) → 정적 파일만 nginx로 서빙. /api는 nginx가 backend로 넘긴다
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# 이미지는 항상 실제 백엔드에 붙는다 (.env는 .dockerignore로 빠지고, 이 값이 우선)
ENV VITE_USE_MOCK=false
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
