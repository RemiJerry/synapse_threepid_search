"""
Synapse Third-Party ID Search Module

A Synapse module that enables searching users by email and phone number
via both a dedicated HTTP API endpoint and the standard user_directory/search
interface (via monkey-patch).

Configuration (in homeserver.yaml):

    modules:
      - module: "synapse_threepid_search.ThreepidSearchModule"
        config:
          enable_email_search: true       # Allow email search (default: false)
          enable_phone_search: true       # Allow phone search (default: false)
          enhance_user_directory: false   # Patch user_directory/search (default: false)
          auto_username_from_email: false # Auto-generate username from email on register (default: false)
          fail_if_no_email: false         # Require email for registration (default: false)

API endpoints (require a valid Matrix access token):

    GET /_synapse/client/threepid_search?address=xxx&exact=true
    GET /_synapse/client/threepid_search?medium=email&address=xxx
    GET /_synapse/client/threepid_search/health
"""

import logging
from typing import Any, Dict, List, Optional

from synapse.http.server import DirectServeJsonResource
from synapse.module_api import ModuleApi
from twisted.web.server import Request

logger = logging.getLogger(__name__)


class ThreepidSearchResource(DirectServeJsonResource):
    """HTTP resource: handle third-party identifier search requests."""

    isLeaf = True

    def __init__(self, module_api: ModuleApi, config: Dict[str, Any]):
        super().__init__()
        self.api = module_api
        self.config = config

    async def _async_render_GET(self, request: Request) -> tuple:
        """Handle GET search request."""
        try:
            await self.api.get_user_by_req(request)
        except Exception as e:
            logger.warning("threepid_search: auth failed: %s", e)
            request.setResponseCode(401)
            return 401, {
                "errcode": "M_UNKNOWN_TOKEN",
                "error": "Invalid access token",
            }

        args = request.args
        medium = _get_arg(args, b"medium")
        address = _get_arg(args, b"address", "")
        exact_str = _get_arg(args, b"exact", "true")
        exact = exact_str.lower() in ("true", "1", "yes")
        limit_str = _get_arg(args, b"limit", "20")
        try:
            limit = min(int(limit_str), 100)
        except ValueError:
            limit = 20

        if not address:
            return 400, {
                "errcode": "M_MISSING_PARAM",
                "error": "Missing 'address' parameter",
            }

        # Filter mediums based on config switches
        if medium:
            if not self._is_medium_enabled(medium):
                return 403, {
                    "errcode": "M_FORBIDDEN",
                    "error": f"Search by {medium} is disabled",
                }
            mediums = [medium]
        else:
            mediums = []
            if self.config.get("enable_email_search", False):
                mediums.append("email")
            if self.config.get("enable_phone_search", False):
                mediums.append("msisdn")

        if not mediums:
            return 403, {
                "errcode": "M_FORBIDDEN",
                "error": "All third-party ID searches are disabled",
            }

        results = await self._search_threepid(mediums, address, exact, limit)

        return 200, {
            "results": results,
            "count": len(results),
        }

    def _is_medium_enabled(self, medium: str) -> bool:
        """Check if a medium type is enabled in config."""
        if medium == "email":
            return self.config.get("enable_email_search", False)
        elif medium == "msisdn":
            return self.config.get("enable_phone_search", False)
        return False

    async def _search_threepid(
        self,
        mediums: List[str],
        address: str,
        exact: bool,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Query user_threepids table."""
        db = self.api._store.db_pool
        all_results: List[Dict[str, Any]] = []

        for m in mediums:
            try:
                if exact:
                    rows = await db.simple_select_list(
                        table="user_threepids",
                        keyvalues={"medium": m, "address": address},
                        retcols=("user_id", "medium", "address"),
                        desc="threepid_search_exact",
                    )
                else:
                    def _search_txn(txn, _m=m, _addr=address, _lim=limit):
                        sql = """
                            SELECT user_id, medium, address
                            FROM user_threepids
                            WHERE medium = ? AND address LIKE ?
                            LIMIT ?
                        """
                        txn.execute(sql, (_m, f"%{_addr}%", _lim))
                        return txn.fetchall()

                    rows = await db.runInteraction(
                        "threepid_search_fuzzy",
                        _search_txn,
                    )

                for row in rows:
                    user_id, row_medium, row_address = row
                    all_results.append({
                        "user_id": user_id,
                        "medium": row_medium,
                        "address": row_address,
                    })
                    if len(all_results) >= limit:
                        break
            except Exception as e:
                logger.error("threepid_search: query %s failed: %s", m, e)
                continue

            if len(all_results) >= limit:
                break

        return all_results[:limit]


class ThreepidHealthResource(DirectServeJsonResource):
    """Health check endpoint."""

    isLeaf = True

    async def _async_render_GET(self, request: Request) -> tuple:
        return 200, {"status": "ok", "module": "synapse_threepid_search"}


class ThreepidSearchModule:
    """
    Synapse module for searching users by email and phone number.

    homeserver.yaml configuration:

        modules:
          - module: "synapse_threepid_search.ThreepidSearchModule"
            config:
              enable_email_search: true
              enable_phone_search: false
              enhance_user_directory: true
              auto_username_from_email: false
              fail_if_no_email: false
    """

    def __init__(self, config: Dict[str, Any], api: ModuleApi):
        self.api = api
        self.config = config

        email_on = config.get("enable_email_search", False)
        phone_on = config.get("enable_phone_search", False)

        logger.info(
            "threepid_search: initializing (email_search=%s, phone_search=%s, "
            "enhance_directory=%s, auto_username=%s)",
            email_on,
            phone_on,
            config.get("enhance_user_directory", False),
            config.get("auto_username_from_email", False),
        )

        # Register HTTP endpoints
        search_resource = ThreepidSearchResource(api, config)
        api.register_web_resource(
            "/_synapse/client/threepid_search",
            search_resource,
        )
        health_resource = ThreepidHealthResource()
        api.register_web_resource(
            "/_synapse/client/threepid_search/health",
            health_resource,
        )
        logger.info(
            "threepid_search: registered /_synapse/client/threepid_search"
        )

        # Monkey-patch user_directory handler
        if config.get("enhance_user_directory", False):
            if email_on or phone_on:
                self._patch_user_directory_handler()
            else:
                logger.warning(
                    "threepid_search: enhance_user_directory is enabled but "
                    "both email and phone search are disabled, skipping patch"
                )

        # Register username generation callback
        if config.get("auto_username_from_email", False):
            api.register_password_auth_provider_callbacks(
                get_username_for_registration=self.get_username_for_registration,
            )
            logger.info("threepid_search: registered username generation callback")

    def _patch_user_directory_handler(self):
        """Monkey-patch user_directory handler to support email/phone search."""
        try:
            hs = self.api._hs
            handler = hs.get_user_directory_handler()
            original_search_users = handler.search_users

            email_enabled = self.config.get("enable_email_search", False)
            phone_enabled = self.config.get("enable_phone_search", False)

            async def enhanced_search_users(
                user_id: str, search_term: str, limit: int
            ):
                # 1. Call original search
                results = await original_search_users(user_id, search_term, limit)

                # 2. Query user_threepids for email/phone matches
                threepid_matches = await self._search_threepids_for_directory(
                    search_term, limit, email_enabled, phone_enabled
                )

                # 3. Merge results (deduplicate)
                existing_ids = {r["user_id"] for r in results["results"]}
                for match in threepid_matches:
                    if match["user_id"] not in existing_ids:
                        results["results"].append(match)
                        existing_ids.add(match["user_id"])
                        if len(results["results"]) >= limit:
                            break

                results["results"] = results["results"][:limit]
                return results

            handler.search_users = enhanced_search_users
            logger.info(
                "threepid_search: patched user_directory handler "
                "(email=%s, phone=%s)",
                email_enabled,
                phone_enabled,
            )

        except Exception as e:
            logger.error(
                "threepid_search: failed to patch user_directory handler: %s", e
            )

    async def _search_threepids_for_directory(
        self,
        search_term: str,
        limit: int,
        email_enabled: bool,
        phone_enabled: bool,
    ) -> List[Dict[str, Any]]:
        """Search user_threepids and return user profile info."""
        db = self.api._store.db_pool

        # Build medium filter
        mediums: List[str] = []
        if email_enabled:
            mediums.append("email")
        if phone_enabled:
            mediums.append("msisdn")

        if not mediums:
            return []

        def _search_txn(txn):
            placeholders = ",".join("?" for _ in mediums)
            sql = f"""
                SELECT ut.user_id, ut.medium, ut.address,
                       p.displayname, p.avatar_url
                FROM user_threepids ut
                LEFT JOIN profiles p ON ut.user_id = p.full_user_id
                WHERE ut.medium IN ({placeholders})
                  AND ut.address LIKE ?
                LIMIT ?
            """
            params = mediums + [f"%{search_term}%", limit]
            txn.execute(sql, params)
            return txn.fetchall()

        try:
            rows = await db.runInteraction(
                "threepid_directory_search",
                _search_txn,
            )

            results = []
            for row in rows:
                user_id, medium, address, displayname, avatar_url = row
                # Use email local part as fallback display name
                if not displayname and medium == "email" and "@" in address:
                    displayname = address.split("@")[0]
                results.append({
                    "user_id": user_id,
                    "display_name": displayname,
                    "avatar_url": avatar_url,
                })

            return results

        except Exception as e:
            logger.error("threepid_search: directory search failed: %s", e)
            return []

    @staticmethod
    def parse_config(config: Any) -> Dict[str, Any]:
        """Validate and return parsed configuration."""
        if not isinstance(config, dict):
            config = {}

        return {
            "enable_email_search": bool(config.get("enable_email_search", False)),
            "enable_phone_search": bool(config.get("enable_phone_search", False)),
            "enhance_user_directory": bool(config.get("enhance_user_directory", False)),
            "auto_username_from_email": bool(
                config.get("auto_username_from_email", False)
            ),
            "fail_if_no_email": bool(config.get("fail_if_no_email", False)),
        }

    async def get_username_for_registration(
        self,
        uia_results: dict,
        params: dict,
    ) -> Optional[str]:
        """Auto-generate username from email during registration."""
        email_result = uia_results.get("m.login.email.identity", {})
        email = email_result.get("address", "")

        if not email:
            if self.config.get("fail_if_no_email", False):
                raise Exception("Registration requires an email address")
            return None

        username = email.split("@")[0].lower()
        username = "".join(
            c for c in username if c.isalnum() or c in ".-_"
        )

        if not username:
            return None

        logger.info("threepid_search: auto-generating username '%s'", username)
        return username


def _get_arg(args: dict, key: bytes, default: str = "") -> str:
    """Safely extract a request argument."""
    values = args.get(key)
    if values and len(values) > 0:
        return values[0].decode("utf-8", errors="replace")
    return default
