# Twiggy Genie

Twiggy Genie is a food-ordering project for people who want to find a meal, adjust their cart and confirm an order through chat.

## Proposed architecture

The Genie web app and external AI assistants will use the same authenticated MCP server at `/mcp`. The commerce backend will enforce dietary restrictions, allergens and budget limits across both paths.

Before checkout, `preview_order` will show the cart and issue a short-lived confirmation ID. Changing the cart will invalidate that preview.

[![Proposed architecture showing Genie and external clients sharing one MCP server, commerce services and PostgreSQL](docs/architecture.svg)](docs/architecture.svg)
