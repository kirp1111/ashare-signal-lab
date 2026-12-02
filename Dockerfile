ARG PYTHON_BASE=python:3.12-slim
FROM ${PYTHON_BASE}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY main.py reporting.py ./
COPY data/demo.csv data/demo.csv
RUN mkdir /app/output && chown 10001:10001 /app/output

USER 10001:10001
ENTRYPOINT ["python", "main.py"]
CMD ["--help"]
