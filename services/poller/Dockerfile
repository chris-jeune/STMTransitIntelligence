#Create the Poller Dockerfile

FROM python:3.12-slim

WORKDIR /app

COPY libs/transit_core/ ./libs/transit_core/
COPY services/poller/requirements.txt ./services/poller/requirements.txt

RUN pip install --no-cache-dir ./libs/transit_core \
    && pip install --no-cache-dir -r services/poller/requirements.txt

COPY services/poller/stm_poller/ ./stm_poller/

ENV PYTHONUNBUFFERED=1 \
    SINK=s3 \
    STM_API_KEY_PARAM=/transit/stm/api_key

CMD ["python", "-m", "stm_poller"]
