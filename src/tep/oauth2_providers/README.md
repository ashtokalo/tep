# OAuth2 Provider Configuration

Each `.json` file in this directory defines an OAuth2 provider for email authentication.
Files are loaded automatically — add a new file to add a new provider, no code changes needed.

## File naming

`<provider_name>.json` — the file name (without extension) becomes the provider identifier
used in commands: `tep oauth <provider_name> <email> <secret>`

## Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | yes | Human-readable provider name, shown in UI |
| `auth_url` | string | yes | OAuth2 authorization endpoint URL |
| `token_url` | string | yes | OAuth2 token exchange endpoint URL |
| `client_id` | string | yes* | OAuth2 application Client ID |
| `client_secret` | string | no | OAuth2 application Client Secret |
| `scope` | string | yes | Space-separated OAuth2 scopes for IMAP/SMTP access |
| `redirect_port` | integer | yes | Local HTTP server port for redirect. `0` = no server (manual code entry) |
| `redirect_uri` | string | no | Custom redirect URI (used when `redirect_port` is `0`) |
| `extra_params` | object | no | Additional URL parameters for authorization request |
| `register_url` | string | no | URL where users can register their own OAuth2 app |
| `imap_servers` | array | yes | List of IMAP server hostnames for auto-detection |

*If `client_id` is empty, the user will be prompted to register their own OAuth2 application
and provide credentials on first use. Credentials are stored in `~/.config/tep/oauth2/<provider>_creds.json`.

## Redirect modes

**Localhost redirect** (`redirect_port` > 0): tep starts a local HTTP server on the specified port.
After authorization, the browser redirects to `http://localhost:<port>?code=...` and tep captures the code automatically.
The port may shift by +10..+100 if occupied. Register a range of ports with the provider if needed.

**Manual code entry** (`redirect_port` = 0): the provider shows the authorization code on their page.
The user copies it and pastes into the terminal. Set `redirect_uri` to the provider's verification page URL.

## Example: adding a new provider

Create `myprovider.json`:

```json
{
  "name": "My Provider",
  "auth_url": "https://auth.myprovider.com/oauth2/authorize",
  "token_url": "https://auth.myprovider.com/oauth2/token",
  "client_id": "your-client-id",
  "client_secret": "your-client-secret",
  "scope": "imap smtp",
  "redirect_port": 8425,
  "extra_params": {},
  "imap_servers": ["imap.myprovider.com"]
}
```

Then use: `tep oauth myprovider user@myprovider.com <secret>`

## Security

- `client_id` / `client_secret` in these files are **application credentials**, not user credentials.
  They identify the tep application to the OAuth2 provider. This is standard practice for
  desktop/CLI applications (see RFC 8252).
- User tokens (access_token, refresh_token) are stored separately in encrypted files
  under `~/.config/tep/oauth2/`, protected by a per-account secret.
- PKCE (RFC 7636) is used for all authorization requests regardless of whether
  `client_secret` is provided.
