# Development server only. Production hosting is not decided yet (DECISIONS, open questions).
FROM node:22-slim
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN chown -R node:node /srv
USER node
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
