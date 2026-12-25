# FaxNet Gateway

FaxNet is a small, self-hosted internet bridge for legacy fax machines. It
provides a local HTTP API and job queue for sending and receiving fax payloads.
The analog signal path still needs hardware: connect the fax machine to a USB/
serial modem or a SIP/T.38 ATA, then point that adapter at the FaxNet API.

## Run

Requires Python 3.10+ and no third-party packages.

```sh
python faxnet.py
```

Set `FAXNET_PROVIDER_URL` to an HTTP endpoint that accepts:

```json
{"destination":"+15551212","filename":"invoice.pdf","content_base64":"..."}
```

Optional settings: `FAXNET_PROVIDER_TOKEN`, `FAXNET_HOST`, `FAXNET_PORT`, and
`FAXNET_DATA` (defaults to `./data`).

## API

Create an outbound job:

```sh
curl -X POST http://127.0.0.1:8080/api/send -H 'Content-Type: application/json' \
  -d '{"destination":"+15551212","filename":"note.txt","content_base64":"SGVsbG8gZnJvbSBGYXhOZXQh"}'
```

Adapters or providers can post inbound faxes to `/api/inbound` with the same
payload shape. Inspect recent jobs at `/api/jobs`; health is at `/api/health`.

## Safety and scope

The gateway does not pretend to replace FCC/telecom-certified fax hardware.
Keep it on a trusted LAN, add authentication before exposing it beyond that
LAN, and use a provider that supports your country and fax format. `Adapter` in
`faxnet.py` is the extension point for real modem or T.38 integration.

## License

MIT

