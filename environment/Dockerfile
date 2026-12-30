FROM python:3.11.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ROUTERECOVER_DB_PATH=/tmp/routerecover_eval.db

WORKDIR /workspace

COPY requirements.txt /workspace/requirements.txt
# Zero mandatory runtime deps; pytest included for Harbor compatibility
RUN pip install --no-cache-dir -r /workspace/requirements.txt

# Copy ONLY unsolved baseline app; solution/ and tests/ are intentionally excluded.
COPY app /workspace/app

CMD ["python3", "-m", "unittest", "--help"]
