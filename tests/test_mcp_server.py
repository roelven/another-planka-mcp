"""Tests for MCP server configuration: transport modes and edge-auth model."""

import pytest
from unittest.mock import patch, AsyncMock, MagicMock
import os
import sys
import importlib

# Add project root to path so we can import mcp_server
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))


def reload_mcp_server():
    """Reload mcp_server module to pick up env changes."""
    import mcp_server
    return importlib.reload(mcp_server)


class TestServerTransportConfig:
    """Test that the server configures transport correctly.

    The server has NO application-level auth in any mode: remote access is
    authenticated at the edge by Cloudflare Access in front of the public
    hostname. These tests assert the origin stays unauthenticated.
    """

    def test_stdio_transport_no_auth(self):
        """In stdio mode, FastMCP should be created without auth."""
        env = {
            "MCP_TRANSPORT": "stdio",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()
            assert mcp_server.transport == "stdio"
            assert mcp_server.mcp.auth is None

    def test_default_transport_is_stdio(self):
        """When MCP_TRANSPORT is not set, default to stdio with no auth."""
        env = {
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("MCP_TRANSPORT", None)
            mcp_server = reload_mcp_server()
            assert mcp_server.transport == "stdio"
            assert mcp_server.mcp.auth is None

    def test_http_transport_no_origin_auth(self):
        """Streamable-http mode must NOT set up origin auth (edge-auth model)."""
        env = {
            "MCP_TRANSPORT": "streamable-http",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()
            assert mcp_server.transport == "streamable-http"
            assert mcp_server.mcp.auth is None
            # Legacy OAuth env vars must be ignored
            os.environ["MCP_CLIENT_ID"] = "legacy-client-id"
            os.environ["MCP_CLIENT_SECRET"] = "legacy-client-secret"
            mcp_server = reload_mcp_server()
            assert mcp_server.mcp.auth is None


class TestFastMCPInstance:
    """Test that the FastMCP instance is configured correctly."""

    def test_mcp_instance_exists(self):
        """The mcp instance should always be created."""
        env = {
            "MCP_TRANSPORT": "stdio",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()
            assert mcp_server.mcp is not None
            assert mcp_server.mcp.name == "planka_mcp"

    def test_mcp_tools_registered(self):
        """All expected tools should be registered on the mcp instance."""
        env = {
            "MCP_TRANSPORT": "stdio",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()

            expected_tools = [
                "planka_get_workspace",
                "planka_list_cards",
                "planka_find_and_get_card",
                "planka_get_card",
                "planka_create_card",
                "planka_update_card",
                "planka_delete_card",
                "planka_add_task",
                "planka_update_task",
                "planka_delete_task",
                "planka_add_card_label",
                "planka_remove_card_label",
            ]
            registered = [t.name for t in mcp_server.mcp._tool_manager._tools.values()]
            for tool_name in expected_tools:
                assert tool_name in registered, f"Tool '{tool_name}' not registered"


class TestServerLifespan:
    """Test the server lifespan context manager."""

    @pytest.mark.asyncio
    async def test_lifespan_initializes_instances(self):
        """Lifespan should initialize api_client and cache."""
        env = {
            "MCP_TRANSPORT": "stdio",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()

            with patch("mcp_server.initialize_auth", new_callable=AsyncMock, return_value="test-token"):
                with patch("mcp_server.PlankaAPIClient") as mock_client_cls:
                    mock_client = MagicMock()
                    mock_client.close = AsyncMock()
                    mock_client_cls.return_value = mock_client

                    async with mcp_server.server_lifespan(mcp_server.mcp):
                        import planka_mcp.instances as instances
                        assert instances.api_client is mock_client
                        assert instances.cache is not None

    @pytest.mark.asyncio
    async def test_lifespan_cleans_up_on_exit(self):
        """Lifespan should close api_client on exit."""
        env = {
            "MCP_TRANSPORT": "stdio",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()

            with patch("mcp_server.initialize_auth", new_callable=AsyncMock, return_value="test-token"):
                with patch("mcp_server.PlankaAPIClient") as mock_client_cls:
                    mock_client = MagicMock()
                    mock_client.close = AsyncMock()
                    mock_client_cls.return_value = mock_client

                    async with mcp_server.server_lifespan(mcp_server.mcp):
                        pass

                    mock_client.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_lifespan_ignores_legacy_oauth_env(self):
        """Lifespan must not touch OAuth client registration even if legacy vars are set."""
        env = {
            "MCP_TRANSPORT": "streamable-http",
            "MCP_CLIENT_ID": "legacy-client-id",
            "MCP_CLIENT_SECRET": "legacy-client-secret",
            "PLANKA_BASE_URL": "https://planka.example.com",
            "PLANKA_API_TOKEN": "test-token",
        }
        with patch.dict(os.environ, env, clear=False):
            mcp_server = reload_mcp_server()

            with patch("mcp_server.initialize_auth", new_callable=AsyncMock, return_value="test-token"):
                with patch("mcp_server.PlankaAPIClient") as mock_client_cls, \
                     patch("fastmcp.server.auth.providers.in_memory.InMemoryOAuthProvider") as mock_provider_cls:
                    mock_client = MagicMock()
                    mock_client.close = AsyncMock()
                    mock_client_cls.return_value = mock_client

                    async with mcp_server.server_lifespan(mcp_server.mcp):
                        pass

                    mock_provider_cls.assert_not_called()
