# Works on Oracle Always Free ARM (aarch64) and AMD micro (x86_64): node:22-slim is multi-arch and the
# okx-auth binary is published for linux-arm64 and linux-x64.
FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Install the OKX CLI (its postinstall downloads okx-auth) into a fixed, world-readable location.
RUN mkdir -p /opt/okx && HOME=/opt/okx npm install -g @okx_ai/okx-trade-cli && chmod -R a+rX /opt/okx \
    && test -x /opt/okx/.okx/bin/okx-auth
ENV OKX_AUTH_BIN=/opt/okx/.okx/bin/okx-auth
WORKDIR /app
COPY requirements.txt .
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY strategy_promotion_policy.json quant_policy.json ./
COPY strategies ./strategies
COPY exchanges ./exchanges
# exit_ml_forward.py (the research-only forward exit-ML observer) imports backtest.exit_ml; without this package
# every forward_paper cycle logged "No module named 'backtest'". Only stdlib + httpx are imported at module load.
COPY backtest ./backtest
RUN useradd -r -u 10001 -m bot && mkdir -p /data && chown bot /data
USER bot
ENV PATH=/venv/bin:$PATH DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python", "bot.py"]
