FROM node:20-alpine AS builder

WORKDIR /app

# Copy package files
COPY package*.json ./

# Install dependencies
RUN npm ci

# Copy source code
COPY . .

# Build application
RUN npm run build

# Production image
FROM node:20-alpine

WORKDIR /app

# Copy build output
# 已移除 output: 'standalone'（见 next.config.js 注释），没有 .next/standalone
# 产物可拷。非 standalone 模式下 `npm start`（next start）需要完整的
# .next、node_modules 与 package.json
COPY --from=builder /app/public ./public
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package.json ./package.json

# Expose port
EXPOSE 3000

# Start command
# 原 CMD ["node", "server.js"] 依赖 standalone 产物，已随
# output: 'standalone' 一并移除，改用标准 npm start
CMD ["npm", "start"]
