FROM python:3.12-slim
WORKDIR /app
COPY faxnet.py README.md ./
ENV FAXNET_HOST=0.0.0.0 FAXNET_PORT=8080 FAXNET_DATA=/data
VOLUME ["/data"]
EXPOSE 8080
CMD ["python", "faxnet.py"]

