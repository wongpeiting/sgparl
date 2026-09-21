FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sgparl ./sgparl
COPY newsroom ./newsroom
ENV NEWSROOM_DB=/data/newsroom_index.db
EXPOSE 8080
CMD ["uvicorn", "newsroom.app:build_production_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8080"]
