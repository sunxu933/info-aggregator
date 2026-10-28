#!/bin/bash

echo "Deploying Intelligent Information Aggregation Platform..."

# Check Docker installation
if ! command -v docker &> /dev/null; then
    echo "Error: Docker is not installed"
    exit 1
fi

# Check docker-compose installation
if ! command -v docker-compose &> /dev/null; then
    echo "Error: docker-compose is not installed"
    exit 1
fi

# Copy environment variables template
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env file, please configure environment variables"
fi

# Build and start
docker-compose build
docker-compose up -d

echo "Deployment completed!"
echo "Visit http://localhost:3000 to view the frontend"
echo "Visit http://localhost:8000/docs to view API documentation"
