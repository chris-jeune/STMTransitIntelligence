"""
How the API is published, shared by v1 and v2 so they stay indistinguishable:

  * the OpenAPI document names the public URL (API Gateway, the canary facade) and the API-key header the
    gateway requires, so SwaggerHub's "Try it out" can call the live service;
  * CORS lets a browser on another origin (SwaggerHub) read the responses;
  * ROUTE_ID_PATTERN and STOP_ID_PATTERN reject malformed ids before any DynamoDB call.

The gateway, not the apps, checks the key: the scheme here only documents it.
"""


SERVER_URL = "https://ltrmgs83c4.execute-api.us-east-2.amazonaws.com/prod"
API_KEY_HEADER = "x-api-key"
ROUTE_ID_PATTERN = r"^[A-Za-z0-9]{1,6}$"  # STM route ids are short numbers (e.g. 51, 747)
STOP_ID_PATTERN = r"^[A-Za-z0-9]{1,10}$"  # GTFS stop ids (STM: 5-digit numbers, e.g. 52431)


def extend(spec: dict) -> dict:
    """Add the public server and the API-key scheme to a generated OpenAPI document."""
    spec["servers"] = [{"url": SERVER_URL, "description": "API Gateway: canary facade in front of v1 and v2"}]
    spec.setdefault("components", {})["securitySchemes"] = {
        "apiKey": {"type": "apiKey", "in": "header", "name": API_KEY_HEADER},
    }
    spec["security"] = [{"apiKey": []}]
    return spec


def install(app) -> None:
    """Serve the extended OpenAPI document and allow cross-origin GETs (identical for v1 and v2)."""
    from fastapi.middleware.cors import CORSMiddleware  # here, so the patterns import without FastAPI
    from fastapi.openapi.utils import get_openapi

    def openapi() -> dict:
        if app.openapi_schema is None:
            app.openapi_schema = extend(get_openapi(
                title=app.title, version=app.version, description=app.description, routes=app.routes))
        return app.openapi_schema

    app.openapi = openapi
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"],
                       allow_headers=[API_KEY_HEADER, "content-type"])
