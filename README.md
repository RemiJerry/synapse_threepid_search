# synapse-threepid-search

A [Synapse](https://github.com/element-hq/synapse) module that enables searching users by **email** and **phone number**, with fine-grained configuration switches.

## Features

- **Email search** - Search Matrix users by email address (exact or fuzzy)
- **Phone search** - Search Matrix users by phone number (exact or fuzzy)
- **User directory enhancement** - Monkey-patches the standard `/_matrix/client/v3/user_directory/search` endpoint so clients like Element Web can search by email/phone natively
- **Auto username generation** - Optionally auto-generate usernames from email during registration
- **Fine-grained control** - Each feature can be independently enabled/disabled via `homeserver.yaml`

## Installation

```bash
pip install synapse-threepid-search
```

Or install directly from GitHub:

```bash
pip install git+https://github.com/RemiJerry/synapse-threepid-search.git
```

## Configuration

Add to your `homeserver.yaml`:

```yaml
modules:
  - module: "synapse_threepid_search.ThreepidSearchModule"
    config:
      # Enable email search (default: false)
      enable_email_search: true

      # Enable phone number search (default: false)
      enable_phone_search: false

      # Patch the standard user_directory/search endpoint (default: false)
      # Requires at least one of enable_email_search or enable_phone_search to be true
      enhance_user_directory: true

      # Auto-generate username from email on registration (default: false)
      auto_username_from_email: false

      # Require email for registration (default: false)
      fail_if_no_email: false
```

Restart Synapse after configuration changes.

## Configuration Reference

| Parameter | Default | Description |
|-----------|---------|-------------|
| `enable_email_search` | `false` | Allow searching users by email address |
| `enable_phone_search` | `false` | Allow searching users by phone number |
| `enhance_user_directory` | `false` | Monkey-patch the standard `user_directory/search` API to include email/phone results |
| `auto_username_from_email` | `false` | Auto-generate Matrix username from email local part during registration |
| `fail_if_no_email` | `false` | Reject registration if no email is provided (only effective when `auto_username_from_email` is true) |

## API Endpoints

All endpoints require a valid Matrix access token.

### Search endpoint

```
GET /_synapse/client/threepid_search
```

| Parameter | Default | Description |
|-----------|---------|-------------|
| `address` | (required) | Search keyword (email or phone) |
| `medium` | (all enabled) | Filter by `email` or `msisdn` |
| `exact` | `true` | Exact match (`true`) or fuzzy/LIKE search (`false`) |
| `limit` | `20` | Max results (up to 100) |

**Example:**

```bash
# Exact email search
curl -H "Authorization: Bearer <token>" \
  "https://your-server.com/_synapse/client/threepid_search?address=alice@example.com&exact=true"

# Fuzzy search across all enabled mediums
curl -H "Authorization: Bearer <token>" \
  "https://your-server.com/_synapse/client/threepid_search?address=example.com&exact=false"
```

**Response:**

```json
{
  "results": [
    {
      "user_id": "@alice:example.com",
      "medium": "email",
      "address": "alice@example.com"
    }
  ],
  "count": 1
}
```

### Health check

```
GET /_synapse/client/threepid_search/health
```

## Standard user_directory/search (when `enhance_user_directory` is enabled)

The module patches Synapse's `UserDirectoryHandler.search_users` method so that the standard Matrix client API also returns email/phone matches:

```bash
curl -X POST \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"search_term": "alice@example.com", "limit": 10}' \
  "https://your-server.com/_matrix/client/v3/user_directory/search"
```

This makes email search work natively in **Element Web**, **Element Mobile**, and any other Matrix client.

## How It Works

1. **Dedicated API**: Registers a custom HTTP endpoint that queries the `user_threepids` database table directly
2. **User directory enhancement**: Uses monkey-patching to intercept `UserDirectoryHandler.search_users`, calls the original method, then queries `user_threepids` and merges results (deduplicated)
3. **Username generation**: Registers a `get_username_for_registration` callback via Synapse's Password Auth Provider mechanism

## Synapse Version Compatibility

This module uses `api._hs` (internal HomeServer reference) for the monkey-patch feature. This is an internal API that may change between Synapse versions. If `enhance_user_directory` breaks after an upgrade, set it to `false` — the dedicated API endpoint will continue to work.

## License

Apache-2.0
