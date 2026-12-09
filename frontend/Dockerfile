# KATHAN frontend image (development). Source is mounted at runtime for hot reload.
FROM node:24-alpine

WORKDIR /workspace/frontend

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
