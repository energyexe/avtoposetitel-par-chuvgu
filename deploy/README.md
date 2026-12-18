# Update endpoint

The desktop app reads one HTTPS JSON manifest. Put it at:

`https://chgu.energyexe.ru/updates/manifest.json`

Use `update-manifest.example.json` as the shape. Host the release archive or
installer at the `url` in that manifest and fill in its SHA-256. The current
button checks and reports a version; replacement of a running Windows install
is intentionally a separate release/updater step.

On the server, create `/var/www/chgu-updates/updates`, copy the manifest there,
install the nginx example, obtain the certificate with Certbot, then validate
with `nginx -t` before reloading nginx.
