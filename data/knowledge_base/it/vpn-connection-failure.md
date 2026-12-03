# VPN will not connect: dropped session

## Symptoms
The VPN client shows "disconnected" or keeps retrying after the laptop changed networks or woke from sleep. The gateway and internet are reachable.

## Fix
Reconnect the VPN client. This is low impact (R1): a few seconds offline. Verify the tunnel is connected afterwards.

## Escalate when
Reconnecting fails again with an authentication or certificate error. That is not a dropped session; see the VPN certificate runbook.
