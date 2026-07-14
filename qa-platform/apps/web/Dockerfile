# Next.js frontend for the QA platform (AWS single-VM deploy).
# NEXT_PUBLIC_* is baked into the client bundle at build time, so the gateway
# URL the browser will call must be passed as a build arg.
FROM node:20-slim
WORKDIR /app

# Install deps first for layer caching.
COPY package.json package-lock.json ./
RUN npm ci

# App source (node_modules/.next excluded via .dockerignore).
COPY . .

ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN npm run build

ENV NODE_ENV=production
ENV PORT=3000
EXPOSE 3000
CMD ["npm", "run", "start"]
