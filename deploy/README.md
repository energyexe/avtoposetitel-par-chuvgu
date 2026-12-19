# Update endpoint

The desktop app reads one HTTPS JSON manifest. Put it at:

`https://chgu.energyexe.ru/updates/manifest.json`

Use `update-manifest.example.json` as the shape. Host the release archive or
installer at the `url` in that manifest and fill in its SHA-256. The current
button checks and reports a version; replacement of a running Windows install
is intentionally a separate release/updater step.

On the server, copy the public project checkout and run:

```bash
sudo bash deploy/server-setup-chgu-updates.sh
```

The script creates `/var/www/chgu-updates/updates`, obtains the certificate
with Certbot, installs the nginx site, validates it with `nginx -t`, reloads
nginx, and verifies the manifest URL.
