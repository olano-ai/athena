"""Print the API's OpenAPI document, the input for packages/schemas-ts codegen (ADR-0004)."""

import json

from athena.api.app import create_app

if __name__ == "__main__":
    print(json.dumps(create_app().openapi(), indent=2, sort_keys=True))
