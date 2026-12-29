# Runs generated analysis code. The API starts one container per execution and adds
# the network, memory, process and file limits.
FROM python:3.12-slim
RUN pip install --no-cache-dir --only-binary=:all: \
    numpy==2.6.0 pandas==3.1.2 matplotlib==3.11.2
RUN MPLCONFIGDIR=/opt/mpl python -c "import matplotlib.font_manager" && chmod -R a+rX /opt/mpl
COPY runner.py /opt/runner.py
USER 65534:65534
WORKDIR /work
ENTRYPOINT ["python", "-I", "/opt/runner.py"]
