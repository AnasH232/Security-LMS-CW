# Restrict access with UFW

Confirm access to the VM console or a recoverable snapshot first. Keep the current SSH session open. Find the exact SSH client IP or management network and the intended HTTPS client network, and check the actual SSH port before preparing rules. Examine existing rules with `sudo ufw status numbered`.

Replace `SSH_CIDR`, `SSH_PORT`, and `HTTPS_CIDR` with verified values. Apply corresponding IPv6 rules only if IPv6 access is intended.

```sh
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from SSH_CIDR to any port SSH_PORT proto tcp
sudo ufw allow from HTTPS_CIDR to any port 443 proto tcp
sudo ufw show added
```

Review any existing broad rules, confirm the console recovery path, and keep the current SSH session open when running `sudo ufw enable`. Confirm a second fresh SSH login before closing the first. Confirm the intended client can use HTTPS. If access breaks, use the VM console to review the rules and disable UFW if needed.

Gunicorn uses port 8000 on `127.0.0.1`. PostgreSQL uses a local socket. Keep both services unexposed to the client network. Leaving port 80 closed permits HTTPS-only access. An HTTP redirect for approved clients requires a separate scoped rule for port 80.
