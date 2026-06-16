"""
synapse-threepid-search - Synapse module for searching users by email and phone number.

Usage in homeserver.yaml:

    modules:
      - module: "synapse_threepid_search.ThreepidSearchModule"
        config:
          enable_email_search: true
          enable_phone_search: false
          enhance_user_directory: true
"""

from synapse_threepid_search.search_module import ThreepidSearchModule

__all__ = ["ThreepidSearchModule"]
__version__ = "2.0.0"
