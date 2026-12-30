# Self-Healing Infrastructure with Prometheus, Alertmanager, Ansible, and NGINX

A complete, local self-healing infrastructure demo built with Docker Compose for **Windows 11 + Docker Desktop** (no AWS or cloud account required).

When the `target-nginx` container stops unexpectedly, Prometheus detects the outage via Blackbox Exporter, fires a critical `NginxDown` alert to Alertmanager, and Alertmanager triggers a Flask webhook service that runs an Ansible playbook to automatically restart the NGINX container via the Docker CLI.

## Architecture

```mermaid
flowchart LR
    Nginx["target-nginx<br/>(NGINX :8080->80)"]
    Blackbox["blackbox-exporter<br/>(:9115)"]
    Prom["prometheus<br/>(:9090)"]
    AM["alertmanager<br/>(:9093)"]
    WH["webhook<br/>(Flask + Ansible :5001)"]
    Sock["/var/run/docker.sock"]

    Prom -- "1. Scrape /probe (10s)" --> Blackbox
    Blackbox -- "2. HTTP GET http://target-nginx:80" --> Nginx
    Prom -- "3. Fire NginxDown (for 10s)" --> AM
    AM -- "4. POST /alert" --> WH
    WH -- "5. ansible-playbook restart_nginx.yml" --> Sock
    Sock -. "6. docker start target-nginx" .-> Nginx
```

## Project Structure

```text
self-healing-infra/
├── docker-compose.yml            # Multi-container stack definition
├── README.md                     # Setup, testing, and troubleshooting guide
├── blackbox/
│   └── blackbox.yml              # HTTP probe module configuration
├── prometheus/
│   ├── prometheus.yml            # Scrape targets, Alertmanager, and rule config
│   └── alert_rules.yml           # NginxDown alert rule definition
├── alertmanager/
│   └── alertmanager.yml          # Alert routing to the Ansible webhook
└── webhook/
    ├── Dockerfile                # Python 3.11 + Flask + Ansible + Docker CLI
    ├── webhook.py                # Flask webhook listener triggering Ansible
    └── restart_nginx.yml         # Ansible playbook to restart target-nginx
```

## Prerequisites

- **Windows 11** with **Docker Desktop** installed and running (WSL 2 backend recommended).
- **Docker Compose v2** (included with Docker Desktop; invoked as `docker compose`).
- Free local ports: `8080`, `9090`, `9093`, `9115`, `5001`.

## Step-by-Step Guide

### 1. Start the Stack

Open PowerShell or Windows Terminal in this project folder and run:

```powershell
docker compose up -d --build
```

Verify that all five containers are running:

```powershell
docker compose ps
```

Expected containers on the shared `monitoring` bridge network:

- `target-nginx` (healthy)
- `blackbox-exporter`
- `prometheus`
- `alertmanager`
- `ansible-webhook` (healthy)

### 2. Verify All Services in Your Browser

| Service | URL | What to Verify |
| :--- | :--- | :--- |
| **NGINX** | <http://localhost:8080> | Displays the **"Welcome to nginx!"** page. |
| **Prometheus** | <http://localhost:9090> | Go to **Status → Targets**: both `prometheus` and `nginx_probe` should be **UP**. Go to **Alerts**: `NginxDown` should be **Inactive** (green). |
| **Alertmanager** | <http://localhost:9093> | UI loads cleanly with no active alerts. |
| **Blackbox Exporter** | <http://localhost:9115> | Shows probe status UI and recent probe for `http://target-nginx:80`. |
| **Webhook Health** | <http://localhost:5001/health> | Returns `{"status":"ok"}`. |

You can also query `probe_success{job="nginx_probe"}` in Prometheus → **Graph** and confirm its value is `1`.

### 3. Simulate an NGINX Failure

Open a terminal and stop the NGINX container:

```powershell
docker stop target-nginx
```

Confirm it is stopped:

- `docker ps --filter name=target-nginx` returns no running container.
- Refreshing <http://localhost:8080> fails to connect.

### 4. Watch Auto-Healing in Real Time

Immediately tail the webhook logs:

```powershell
docker compose logs -f webhook
```

### Expected Timeline (~25–40 seconds total)

1. **0–10s**: Prometheus scrapes `blackbox-exporter` and records `probe_success{job="nginx_probe"} == 0`. `NginxDown` enters **Pending**.
2. **+10s**: After the `for: 10s` threshold, `NginxDown` transitions to **Firing** and is sent to Alertmanager.
3. **+5s**: After `group_wait: 5s`, Alertmanager sends a `POST` request to `http://webhook:5001/alert`.
4. **+1–5s**: `webhook.py` runs `ansible-playbook -i localhost, /app/restart_nginx.yml`, executes `docker start target-nginx`, verifies `State.Running == true`, and prints the confirmation message.

Example log output:

```text
ansible-webhook | 2026-12-30 13:10:25 [INFO] Received Alertmanager webhook: status=firing, alert_count=1
ansible-webhook | 2026-12-30 13:10:25 [WARNING] ALERT FIRING: alertname=NginxDown severity=critical instance=http://target-nginx:80 summary=NGINX container (target-nginx) is down
ansible-webhook | 2026-12-30 13:10:25 [INFO] Acquiring remediation lock to trigger Ansible auto-healing...
ansible-webhook | 2026-12-30 13:10:25 [INFO] Executing command: ansible-playbook -i localhost, /app/restart_nginx.yml
ansible-webhook | 2026-12-30 13:10:27 [INFO] === Ansible Playbook STDOUT (exit code 0) ===
...
"msg": "Self-healing complete: container 'target-nginx' has been started (docker start output: 'target-nginx', running=true)."
ansible-webhook | 2026-12-30 13:10:27 [INFO] Self-healing succeeded for NginxDown.
```

### 5. Verify Recovery

- Refresh <http://localhost:8080> — the **"Welcome to nginx!"** page is back online.
- Run `docker ps --filter name=target-nginx` — `target-nginx` is running again.
- In Prometheus (<http://localhost:9090>), `probe_success{job="nginx_probe"}` returns to `1` and `NginxDown` clears on the next evaluation cycle.

## Useful Commands

```powershell
# View logs for a specific service
docker compose logs -f prometheus
docker compose logs -f alertmanager
docker compose logs -f webhook

# Manually test the webhook endpoint (optional)
Invoke-RestMethod -Uri http://localhost:5001/alert -Method Post -ContentType "application/json" -Body '{"status":"firing","alerts":[{"status":"firing","labels":{"alertname":"NginxDown","severity":"critical","instance":"http://target-nginx:80"},"annotations":{"summary":"Manual test"}}]}'

# Stop and remove containers, network, and volumes
docker compose down -v
```

## Troubleshooting (Windows 11 / Docker Desktop)

- **Permission error on `/var/run/docker.sock`**: Ensure Docker Desktop is running with the WSL 2 engine enabled and that your project is accessible to Docker Desktop. On Docker Desktop for Windows, `/var/run/docker.sock` is mounted automatically for Linux containers.
- **Alert stays Pending or doesn't fire**: Check <http://localhost:9090/targets> to verify `nginx_probe` shows `UP` (meaning Prometheus can reach Blackbox Exporter, even when `target-nginx` is stopped — the probe metric value will be `0`).
- **Port already in use**: If port `8080`, `9090`, `9093`, `9115`, or `5001` conflicts with another app, change the left-hand side of the port mapping in `docker-compose.yml` (e.g., `"8081:80"`).
- **Hot-reloading Prometheus config**: Because `--web.enable-lifecycle` is enabled, you can reload Prometheus config changes without restarting via:
  ```powershell
  Invoke-RestMethod -Uri http://localhost:9090/-/reload -Method Post
  ```
- **Line endings**: Keep config and script files saved with Unix (`LF`) line endings to avoid parsing issues inside Linux containers.
