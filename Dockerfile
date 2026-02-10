FROM python:3.12-slim

WORKDIR /app

# Install git for cloning and build essentials
RUN apt-get update && \
    apt-get install -y --no-install-recommends git && \
    rm -rf /var/lib/apt/lists/*

# Clone finary_uapi from GitHub
RUN git clone https://github.com/lasconic/finary_uapi.git /tmp/finary_uapi && \
    cp -r /tmp/finary_uapi/finary_uapi /app/finary_uapi && \
    rm -rf /tmp/finary_uapi

# Install dependencies
RUN pip install --no-cache-dir \
    fastmcp \
    docopt \
    fuzzywuzzy \
    "curl-cffi>=0.13,<0.15"

# Copy the MCP server
COPY mcp_server.py /app/

# Credentials are injected as env vars at runtime:
#   FINARY_EMAIL     — your Finary account email
#   FINARY_PASSWORD  — your Finary account password
# The MFA code is provided interactively via the signin tool.

ENTRYPOINT ["python", "mcp_server.py"]
