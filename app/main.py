from fastapi import FastAPI, HTTPException, Request

from app.hubspot import upsert_contact

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/webhooks/tally")
async def receive_tally_webhook(request: Request):
    payload = await request.json()

    if payload.get("eventType") != "FORM_RESPONSE":
        raise HTTPException(400, "Unsupported event type")

    data = payload.get("data", {})

    fields = {
        field["label"].lower(): field.get("value") for field in data.get("fields", [])
    }

    contact = {
        "firstname": fields.get("first name"),
        "lastname": fields.get("last name"),
        "email": fields.get("email"),
        "company": fields.get("company"),
        "phone": fields.get("phone"),
    }

    if not contact["email"]:
        raise HTTPException(400, "Email is required")

    result = await upsert_contact(contact)

    print(f"HubSpot contact {result['action']}: {result['id']}")

    return {
        "received": True,
        "hubspot": result,
    }
