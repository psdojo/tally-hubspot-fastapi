import os

import httpx
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("HUBSPOT_ACCESS_TOKEN")
BASE_URL = "https://api.hubapi.com"


async def upsert_contact(fields: dict):
    headers = {"Authorization": f"Bearer {TOKEN}"}

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        headers=headers,
        timeout=10,
    ) as client:
        email = fields["email"]

        response = await client.post(
            "/crm/v3/objects/contacts/search",
            json={
                "filterGroups": [
                    {
                        "filters": [
                            {
                                "propertyName": "email",
                                "operator": "EQ",
                                "value": email,
                            }
                        ]
                    }
                ],
                "properties": ["email"],
            },
        )
        response.raise_for_status()

        results = response.json()["results"]

        properties = {key: value for key, value in fields.items() if value is not None}

        if results:
            contact_id = results[0]["id"]

            response = await client.patch(
                f"/crm/v3/objects/contacts/{contact_id}",
                json={"properties": properties},
            )
            response.raise_for_status()

            return {"action": "updated", "id": contact_id}

        response = await client.post(
            "/crm/v3/objects/contacts",
            json={"properties": properties},
        )
        response.raise_for_status()

        return {
            "action": "created",
            "id": response.json()["id"],
        }
