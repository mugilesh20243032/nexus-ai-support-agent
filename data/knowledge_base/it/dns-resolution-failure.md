# DNS resolution failure

## Symptoms
Websites and internal tools "cannot be found" while the network icon shows connected. Pinging an IP address works but names do not resolve. The diagnostics show DNS lookups failing, often with an unexpected DNS server (for example a home router or hotel address).

## Fix
Flush the DNS cache and restore the organization's DNS servers. This is a moderate-risk change (R2) and needs approval; the previous server list is recorded first so it can be restored. Verify that DNS lookups succeed afterwards.

## Escalate when
DNS still fails with the correct servers configured: a network engineer (dns, networking) should check the DNS service and firewall.
