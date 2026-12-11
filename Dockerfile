FROM debian:12-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY branch_stream branch_stream
COPY tests tests
RUN python3 -c 'import sys; assert sys.version_info[:3] == (3, 11, 2), sys.version'
CMD ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"]
