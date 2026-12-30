FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ANSIBLE_LOCALHOST_WARNING=false \
    ANSIBLE_INVENTORY_UNPARSED_WARNING=false \
    ANSIBLE_HOST_KEY_CHECKING=false \
    ANSIBLE_FORCE_COLOR=false

# Install Docker CLI (/usr/bin/docker) so Ansible can restart sibling containers via /var/run/docker.sock.
# Note: On Debian Trixie (python:3.11-slim), docker.io only recommends docker-cli, so
# --no-install-recommends docker.io skips /usr/bin/docker. Install docker-cli explicitly
# (falling back to docker.io on older Debian bases).
RUN apt-get update \
    && (apt-get install -y --no-install-recommends docker-cli || apt-get install -y --no-install-recommends docker.io) \
    && rm -rf /var/lib/apt/lists/* \
    && test -x /usr/bin/docker \
    && /usr/bin/docker --version

WORKDIR /app

# Install Flask and Ansible
RUN pip install --no-cache-dir flask ansible

# Copy webhook server and remediation playbook
COPY webhook.py restart_nginx.yml /app/

EXPOSE 5001

CMD ["python", "/app/webhook.py"]
