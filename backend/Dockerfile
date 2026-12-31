FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY reset_admin.py ./reset_admin.py
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY migrate_json_to_postgres.py ./migrate_json_to_postgres.py
COPY sample_data ./sample_data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
