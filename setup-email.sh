#!/bin/bash
# Saves a Gmail App Password in .env, restarts the backend and checks that Gmail accepts it.
# Usage: bash setup-email.sh      (SMTP_USERNAME must already be set in .env)
set -euo pipefail
cd "$(dirname "$0")"

echo "Gmail account: $(sed -n 's/^SMTP_USERNAME=//p' .env)"
printf "Paste the 16-letter Google App Password (it stays hidden), then press Enter: "
read -rs APP_PASSWORD
echo
APP_PASSWORD=$(printf '%s' "$APP_PASSWORD" | tr -d '[:space:]')
if ! [[ "$APP_PASSWORD" =~ ^[A-Za-z]{16}$ ]]; then
  echo "That is not a 16-letter App Password. Nothing was changed."
  exit 1
fi

# The value is letters only (checked above), so it is safe inside sed.
# The script is passed on stdin so the password never appears in the process list.
TMP=$(mktemp .env.XXXXXX)
trap 'rm -f "$TMP"' EXIT
sed -f /dev/stdin .env > "$TMP" <<< "s/^SMTP_PASSWORD=.*/SMTP_PASSWORD=$APP_PASSWORD/"
chmod 600 "$TMP"
mv "$TMP" .env

echo "Restarting the backend..."
docker compose up -d --force-recreate backend >/dev/null 2>&1
for _ in $(seq 1 40); do curl -sf http://localhost:8000/health >/dev/null && break; sleep 2; done

docker compose exec -T backend python - <<'PY'
import smtplib, ssl, sys
from app.core.config import get_settings
s = get_settings()
try:
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
except smtplib.SMTPAuthenticationError:
    sys.exit("Gmail rejected the App Password. Create a new one and run this script again.")
except OSError as exc:
    sys.exit(f"Could not reach Gmail ({type(exc).__name__}). Check your internet connection.")
print("SUCCESS: Gmail accepted the login. KATHAN will now email the codes.")
PY
