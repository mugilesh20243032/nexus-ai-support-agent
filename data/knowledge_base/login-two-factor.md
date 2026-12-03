# Two-factor authentication (2FA) issues

## Codes are rejected
Authenticator codes are time-based. If codes are always rejected, the phone's clock is usually wrong: the customer should
enable automatic date and time on the device and try again.

## Lost phone or authenticator app
The customer can sign in with one of the ten backup codes generated when 2FA was enabled. Each backup code works once.
After signing in they should disable and re-enable 2FA to register the new device.

## No backup codes
Support cannot remove 2FA on request. A workspace owner can reset 2FA for a member from Admin → Members. If the person who
lost access is the only owner, escalate to tier2 for identity verification.
