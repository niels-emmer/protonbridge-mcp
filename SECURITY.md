# Security Policy

## Supported versions

Only the latest release is supported with security fixes.

## Reporting a vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Report security issues privately via [GitHub's private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing/privately-reporting-a-security-vulnerability) on this repository.

Include:
- A description of the vulnerability and its potential impact
- Steps to reproduce
- Any suggested mitigations if you have them

You can expect an acknowledgement within 72 hours and a resolution or status update within 14 days.

## Threat model

This project is designed for **single-user LAN use**. The security boundary is your home or office network. It is explicitly **not** designed to be exposed to the internet.

Known accepted risks:

- **No TLS on the internal Docker network.** IMAP/SMTP traffic between the `mcp` and `bridge` containers is unencrypted plain TCP. This is intentional — both containers run on the same host, and encrypting loopback traffic would add complexity with no meaningful security benefit.
- **Unencrypted pass store.** The GPG key used by `pass` inside the bridge container has no passphrase. The credential store is protected by Docker volume permissions (i.e., host-OS access controls), not by an additional encryption layer.
- **Self-signed TLS certificate.** Proton Bridge uses a self-signed certificate for its local IMAP/SMTP endpoints. Certificate verification is disabled for the internal connection (only when `BRIDGE_SSL=true`; the default compose config uses plain TCP). This is acceptable because the connection is local to the host.
- **The MCP client is trusted.** The AI assistant connected to this server can call any tool, including `send_message` and `delete_message`. Prompt injection in email content can cause the assistant to invoke these tools; the server does not distinguish human-initiated from model-initiated calls.

If any of these trade-offs are unacceptable for your use case, do not use this project.
