FROM phyrc-2027:isaac-6.0.1
USER root
RUN /isaac-sim/python.sh -m pip install --no-cache-dir --no-deps --target /opt/phyrc-uv uv==0.13.13 && \
    ln -s /opt/phyrc-uv/bin/uv /usr/local/bin/uv
COPY smol-requirements.txt /opt/phyrc-smol/requirements.txt
ENV UV_PYTHON_INSTALL_DIR=/opt/phyrc-smol/python
RUN uv --version | grep 'uv 0.13.13' && \
    uv python install 3.12.16 && \
    uv venv --python 3.12.16 /opt/phyrc-smol/env && \
    uv pip install --no-cache --no-deps --python /opt/phyrc-smol/env/bin/python -r /opt/phyrc-smol/requirements.txt && \
    chmod -R a+rX /opt/phyrc-smol
USER isaac-sim
