FROM node:20-alpine
WORKDIR /app
COPY package*.json ./
RUN npm install --legacy-peer-deps
COPY . .
EXPOSE 3000
ENV PORT=3000
ENV REACT_APP_BACKEND_URL=http://localhost:3001
ENV REACT_APP_QUERY_URL=http://localhost:5001
CMD ["npm", "start"]
