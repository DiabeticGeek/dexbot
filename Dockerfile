FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 6500

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "6500"]
