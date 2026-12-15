FROM registry.access.redhat.com/ubi9/python-311:latest
WORKDIR /opt/app-root/src
# OpenShift runs the container as a random user id in group 0, so the files must be readable by group and others.
COPY --chown=1001:0 requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=1001:0 *.py ./
COPY --chown=1001:0 ui ./ui
RUN chmod -R a+rX /opt/app-root/src
EXPOSE 8080
# One image, three services. The platform sets the command per service (intake:app, review:app or catalog:app).
CMD ["uvicorn", "intake:app", "--host", "0.0.0.0", "--port", "8080"]
