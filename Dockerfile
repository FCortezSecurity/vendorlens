# VendorLens dashboard. Sample data only; nothing is sent anywhere.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt requirements-dashboard.txt ./
RUN pip install --no-cache-dir -r requirements-dashboard.txt

COPY src ./src
COPY tests ./tests
COPY data ./data
COPY docs ./docs
COPY .streamlit ./.streamlit

# Run as a normal user, not root.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8501

# Inside a container the app must listen on all interfaces, or the port
# mapping cannot reach it. Keep it private on the host by publishing the port
# on 127.0.0.1 only:  docker run --rm -p 127.0.0.1:8501:8501 vendorlens
CMD ["streamlit", "run", "src/dashboard/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
