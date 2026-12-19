# Update endpoint

The desktop app reads one HTTPS JSON manifest. Put it at:

`https://chgu.energyexe.ru/updates/manifest.json`

Use `update-manifest.example.json` as the shape. Host the release archive at
the `url` in that manifest and fill in its SHA-256 and byte size. The optional
`installer_url` points to the first-install setup file. The desktop button
checks the manifest and, when the package fields are complete, hands the
download to the separate updater after closing the running app.

On the server, copy the public project checkout and run:

```bash
sudo bash deploy/server-setup-chgu-updates.sh
```

The script creates `/var/www/chgu-updates/updates`, obtains the certificate
with Certbot, installs the nginx site, validates it with `nginx -t`, reloads
nginx, and verifies the manifest URL.
