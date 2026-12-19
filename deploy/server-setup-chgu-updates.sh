#!/usr/bin/env bash
set -euo pipefail

DOMAIN="chgu.energyexe.ru"
WEBROOT="/var/www/chgu-updates"
SITE="/etc/nginx/sites-available/${DOMAIN}"
ENABLED="/etc/nginx/sites-enabled/${DOMAIN}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="${PROJECT_DIR}/deploy/manifest.json"

if [[ "$(id -u)" != "0" ]]; then
  echo "Запустите: sudo bash deploy/server-setup-chgu-updates.sh" >&2
  exit 1
fi
if [[ ! -f "$MANIFEST" ]]; then
  echo "Не найден manifest: $MANIFEST" >&2
  exit 1
fi

install -d -o root -g www-data -m 0755 "$WEBROOT/updates"
install -o root -g www-data -m 0644 "$MANIFEST" "$WEBROOT/updates/manifest.json"

# Temporary HTTP site for the ACME challenge.
cat > "$SITE" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN};
    root ${WEBROOT};
    location ^~ /.well-known/acme-challenge/ { root /var/www/letsencrypt; try_files \$uri =404; }
    location / { try_files \$uri =404; add_header X-Content-Type-Options nosniff always; }
}
EOF
ln -sfn "$SITE" "$ENABLED"
nginx -t
systemctl reload nginx

certbot certonly --webroot -w /var/www/letsencrypt -d "$DOMAIN" \
    --non-interactive --agree-tos --keep-until-expiring \
    --register-unsafely-without-email

cat > "$SITE" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN};
    location ^~ /.well-known/acme-challenge/ { root /var/www/letsencrypt; try_files \$uri =404; }
    location / { return 301 https://\$host\$request_uri; }
}
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name ${DOMAIN};
    root ${WEBROOT};
    ssl_certificate /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    autoindex off;
    location ~ /\. { return 404; }
    location = /updates/manifest.json {
        try_files \$uri =404;
        default_type application/json;
        add_header X-Content-Type-Options nosniff always;
        add_header Cache-Control "no-cache" always;
    }
    location /updates/ {
        try_files \$uri =404;
        add_header X-Content-Type-Options nosniff always;
        add_header Cache-Control "public, max-age=3600" always;
    }
    location / { return 404; }
}
EOF
nginx -t
systemctl reload nginx
curl --fail --silent --show-error --resolve "${DOMAIN}:443:127.0.0.1" \
    "https://${DOMAIN}/updates/manifest.json"
echo
echo "Готово: ${DOMAIN}/updates/manifest.json"
