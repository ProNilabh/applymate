FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY requirements.txt .
RUN pip install -r requirements.txt

# Chromium for the apply co-pilot. Inside a container there is no display, so
# the co-pilot can only run HEADLESS here (mapping tests). For the real
# hand-off flow (headed browser you can take over), run the backend natively
# on your machine — see README "Apply co-pilot".
RUN playwright install --with-deps chromium

COPY app ./app
COPY tests ./tests

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
