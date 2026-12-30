import logging
import subprocess
import sys
import threading
from typing import Any

from flask import Flask, jsonify, request

PLAYBOOK_PATH = "/app/restart_nginx.yml"
TARGET_ALERTNAME = "NginxDown"
PLAYBOOK_TIMEOUT_SECONDS = 60

# Configure clear structured logging to stdout
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger("ansible-webhook")

app = Flask(__name__)
remediation_lock = threading.Lock()


def run_remediation_playbook() -> tuple[int, str, str]:
    """Execute the Ansible playbook to restart the target-nginx container."""
    cmd = [
        "ansible-playbook",
        "-i",
        "localhost,",
        PLAYBOOK_PATH,
    ]
    logger.info("Executing command: %s", " ".join(cmd))

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=PLAYBOOK_TIMEOUT_SECONDS,
        check=False,
    )

    logger.info("=== Ansible Playbook STDOUT (exit code %d) ===\n%s", result.returncode, result.stdout.strip() or "<empty>")
    if result.stderr.strip():
        logger.warning("=== Ansible Playbook STDERR ===\n%s", result.stderr.strip())

    return result.returncode, result.stdout, result.stderr


@app.route("/health", methods=["GET"])
def health() -> tuple[Any, int]:
    """Health check endpoint for Docker Compose."""
    return jsonify({"status": "ok"}), 200


@app.route("/alert", methods=["POST"])
def receive_alert() -> tuple[Any, int]:
    """Receive Alertmanager webhooks and trigger Ansible remediation for NginxDown."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        logger.warning("Received invalid or empty JSON payload.")
        return jsonify({"status": "error", "message": "Invalid JSON payload"}), 400

    alerts = payload.get("alerts", [])
    if not isinstance(alerts, list):
        logger.warning("Payload 'alerts' field is not a list.")
        return jsonify({"status": "error", "message": "'alerts' must be a list"}), 400

    logger.info(
        "Received Alertmanager webhook: status=%s, alert_count=%d",
        payload.get("status", "unknown"),
        len(alerts),
    )

    matching_alerts = [
        alert
        for alert in alerts
        if isinstance(alert, dict)
        and alert.get("status") == "firing"
        and alert.get("labels", {}).get("alertname") == TARGET_ALERTNAME
    ]

    if not matching_alerts:
        ignored_summary = [
            {
                "alertname": a.get("labels", {}).get("alertname", "unknown"),
                "status": a.get("status", "unknown"),
            }
            for a in alerts
            if isinstance(a, dict)
        ]
        logger.info("No firing %s alert found; ignoring payload: %s", TARGET_ALERTNAME, ignored_summary)
        return (
            jsonify(
                {
                    "status": "ignored",
                    "message": f"No firing {TARGET_ALERTNAME} alert in payload",
                    "alerts": ignored_summary,
                }
            ),
            200,
        )

    for alert in matching_alerts:
        logger.warning(
            "ALERT FIRING: alertname=%s severity=%s instance=%s summary=%s",
            alert.get("labels", {}).get("alertname"),
            alert.get("labels", {}).get("severity", "unknown"),
            alert.get("labels", {}).get("instance", "unknown"),
            alert.get("annotations", {}).get("summary", ""),
        )

    logger.info("Acquiring remediation lock to trigger Ansible auto-healing...")
    with remediation_lock:
        try:
            returncode, stdout, stderr = run_remediation_playbook()
        except subprocess.TimeoutExpired:
            logger.error("Ansible playbook timed out after %d seconds.", PLAYBOOK_TIMEOUT_SECONDS)
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": f"Playbook timed out after {PLAYBOOK_TIMEOUT_SECONDS}s",
                        "alertname": TARGET_ALERTNAME,
                    }
                ),
                500,
            )
        except OSError as exc:
            logger.exception("Failed to execute ansible-playbook: %s", exc)
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": str(exc),
                        "alertname": TARGET_ALERTNAME,
                    }
                ),
                500,
            )

    if returncode == 0:
        logger.info("Self-healing succeeded for %s.", TARGET_ALERTNAME)
        return (
            jsonify(
                {
                    "status": "healed",
                    "alertname": TARGET_ALERTNAME,
                    "triggered": len(matching_alerts),
                    "playbook": PLAYBOOK_PATH,
                    "returncode": returncode,
                }
            ),
            200,
        )

    logger.error("Self-healing playbook failed with exit code %d.", returncode)
    return (
        jsonify(
            {
                "status": "failed",
                "alertname": TARGET_ALERTNAME,
                "triggered": len(matching_alerts),
                "playbook": PLAYBOOK_PATH,
                "returncode": returncode,
                "stderr": stderr.strip(),
            }
        ),
        500,
    )


if __name__ == "__main__":
    logger.info("Starting Ansible webhook receiver on 0.0.0.0:5001")
    app.run(host="0.0.0.0", port=5001, threaded=True)
