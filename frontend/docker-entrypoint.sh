#!/bin/sh

mkdir -p /etc/nginx/ssl /etc/nginx/conf.d

setup_cert() {
    DOMAIN=$1
    PREFIX=$2

    if [ -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" ]; then
        echo "Found real certificates for ${DOMAIN}, copying..."
        cp -L "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" "/etc/nginx/ssl/${PREFIX}_fullchain.pem"
        cp -L "/etc/letsencrypt/live/${DOMAIN}/privkey.pem" "/etc/nginx/ssl/${PREFIX}_privkey.pem"
    else
        echo "Real certificates not found for ${DOMAIN}, generating dummy..."
        openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
            -keyout "/etc/nginx/ssl/${PREFIX}_privkey.pem" \
            -out "/etc/nginx/ssl/${PREFIX}_fullchain.pem" \
            -subj "/CN=${DOMAIN}" \
            -addext "subjectAltName=DNS:${DOMAIN},DNS:localhost,IP:127.0.0.1"
    fi
}

setup_cert "pedro.ittori.ru" "pedro"
setup_cert "rms.ittori.ru" "rms"
setup_cert "rms.ittori.online" "rms_online"

HTPASSWD_FILE="/etc/nginx/.htpasswd"
AUTH_INC="/etc/nginx/conf.d/auth_basic.inc"

if [ -n "$NGINX_BASIC_AUTH_USER" ] && [ -n "$NGINX_BASIC_AUTH_PASSWORD" ]; then
    HASH="$(printf '%s' "$NGINX_BASIC_AUTH_PASSWORD" | openssl dgst -sha1 -binary | base64)"
    printf '%s:{SHA}%s\n' "$NGINX_BASIC_AUTH_USER" "$HASH" > "$HTPASSWD_FILE"
    chmod 644 "$HTPASSWD_FILE"
fi

if [ -f "$HTPASSWD_FILE" ] && [ -s "$HTPASSWD_FILE" ]; then
    printf 'auth_basic "RMS Access";\nauth_basic_user_file %s;\n' "$HTPASSWD_FILE" > "$AUTH_INC"
else
    printf '# basic auth disabled\n' > "$AUTH_INC"
fi

exec "$@"
