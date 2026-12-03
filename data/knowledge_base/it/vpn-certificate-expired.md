# VPN certificate expired or invalid

## Symptoms
The VPN client fails with "TLS handshake failed", "certificate expired" or "authentication failed" even though the internet works. Reconnecting does not help.

## Cause
The device's VPN client certificate has expired or was revoked. Re-issuing it changes the device identity in the VPN system.

## Fix
This is a critical identity change (R3). The agent must not attempt it. Escalate to a network engineer with valid VPN certification (vpn, networking). The engineer re-issues the certificate, installs it on the device and confirms the tunnel connects.
