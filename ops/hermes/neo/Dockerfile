FROM python:3.11-slim
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl git jq file ca-certificates && rm -rf /var/lib/apt/lists/*
