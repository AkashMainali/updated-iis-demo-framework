FROM registry.access.redhat.com/ubi9/python-311
COPY --chown=1001:0 . /opt/app
WORKDIR /opt/app
USER 1001
EXPOSE 8080
CMD ["python", "app.py"]
