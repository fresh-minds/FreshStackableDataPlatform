#!/usr/bin/env bash
# Send platform alerts (severity warning/critical) to a real mailbox.
#
# Alertmanager delivers through an authenticated SMTP relay on port 587:
# most home and office connections block outbound port 25, so direct
# delivery to the recipient's mail server does not work. Examples:
#   Gmail            smtp.gmail.com:587      (an app password, needs 2FA)
#   Microsoft 365    smtp.office365.com:587  (the tenant must allow SMTP AUTH)
#
# Usage:
#   ALERT_EMAIL_TO=you@example.org SMTP_USER=sender@example.org \
#   SMTP_PASSWORD_FILE=/path/to/file-with-password \
#   [SMTP_HOST=smtp.gmail.com:587] [SMTP_FROM=sender@example.org] \
#   scripts/configure-alert-email.sh
#
#   scripts/configure-alert-email.sh --remove     # back to Mailhog only
#
# Writes Secret alertmanager-smtp and AlertmanagerConfig uwv-alert-email in
# uwv-monitoring. Neither is in git: the address and the password stay on
# the cluster. Mailhog keeps a copy of every alert (alertmanager-config.yaml).
set -euo pipefail
NS=uwv-monitoring

if [[ "${1:-}" == "--remove" ]]; then
  kubectl -n "$NS" delete alertmanagerconfig uwv-alert-email --ignore-not-found
  kubectl -n "$NS" delete secret alertmanager-smtp --ignore-not-found
  exit 0
fi

: "${ALERT_EMAIL_TO:?set ALERT_EMAIL_TO}"
: "${SMTP_USER:?set SMTP_USER}"
: "${SMTP_PASSWORD_FILE:?set SMTP_PASSWORD_FILE (a file holding only the password)}"
SMTP_HOST="${SMTP_HOST:-smtp.gmail.com:587}"
SMTP_FROM="${SMTP_FROM:-$SMTP_USER}"
[[ -s "$SMTP_PASSWORD_FILE" ]] || { echo "empty or missing $SMTP_PASSWORD_FILE" >&2; exit 1; }

kubectl -n "$NS" create secret generic alertmanager-smtp \
  --from-literal=username="$SMTP_USER" \
  --from-file=password="$SMTP_PASSWORD_FILE" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

kubectl apply -f - >/dev/null <<EOF
apiVersion: monitoring.coreos.com/v1alpha1
kind: AlertmanagerConfig
metadata:
  name: uwv-alert-email
  namespace: $NS
  labels:
    alertmanagerConfig: uwv-platform
spec:
  route:
    receiver: email-external
    groupBy: [alertname, namespace]
    groupWait: 30s
    groupInterval: 5m
    repeatInterval: 12h
    matchers:
      - name: severity
        value: critical|warning
        matchType: "=~"
  receivers:
    - name: email-external
      emailConfigs:
        - to: "$ALERT_EMAIL_TO"
          from: "$SMTP_FROM"
          smarthost: "$SMTP_HOST"
          requireTLS: true
          authUsername: "$SMTP_USER"
          authPassword:
            name: alertmanager-smtp
            key: password
          sendResolved: true
          headers:
            - key: Subject
              value: '[UWV {{ .Status | toUpper }}] {{ .CommonLabels.alertname }} ({{ .CommonLabels.severity }})'
EOF
echo "AlertmanagerConfig uwv-alert-email applied; waiting for Alertmanager to load it"

AM=alertmanager-prometheus-kube-prometheus-alertmanager-0
for _ in $(seq 1 24); do
  if kubectl -n "$NS" get secret alertmanager-prometheus-kube-prometheus-alertmanager-generated \
       -o jsonpath='{.data.alertmanager\.yaml\.gz}' | base64 -d | gunzip | grep -q email-external; then
    break
  fi
  sleep 5
done
sleep 20   # config-reloader

# One test alert; it resolves by itself after 5 minutes.
now=$(date -u +%Y-%m-%dT%H:%M:%SZ); end=$(date -u -d '+5 min' +%Y-%m-%dT%H:%M:%SZ)
kubectl -n "$NS" exec "$AM" -c alertmanager -- wget -qO- --header 'Content-Type: application/json' \
  --post-data "[{\"labels\":{\"alertname\":\"OdapAlertEmailTest\",\"severity\":\"warning\",\"namespace\":\"$NS\"},\"annotations\":{\"summary\":\"Test alert: the alert email route works\",\"description\":\"Sent by scripts/configure-alert-email.sh\"},\"startsAt\":\"$now\",\"endsAt\":\"$end\"}]" \
  http://localhost:9093/api/v2/alerts >/dev/null
echo "Test alert sent; checking delivery (about 1 minute)"
sleep 60
if kubectl -n "$NS" logs "$AM" -c alertmanager --since=2m | grep 'email-external' | grep -qi 'error\|fail'; then
  kubectl -n "$NS" logs "$AM" -c alertmanager --since=2m | grep 'email-external' | tail -2 | cut -c1-400
  echo "Delivery FAILED (see above)" >&2; exit 1
fi
echo "No delivery error; check the inbox of $ALERT_EMAIL_TO for 'OdapAlertEmailTest'."
