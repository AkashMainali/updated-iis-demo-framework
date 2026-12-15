FROM registry.access.redhat.com/ubi9/python-311:latest
WORKDIR /opt/app-root/src
# OpenShift runs the container as a random user id in group 0, so the files must be readable by group and others
# whatever their mode was on the machine that uploaded them.
COPY --chown=1001:0 requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=1001:0 app.py .
RUN chmod 644 requirements.txt app.py
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
