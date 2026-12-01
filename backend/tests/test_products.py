import pytest
from httpx import AsyncClient

from app.modules.products.models import Product


@pytest.mark.asyncio
async def test_list_admin_products(client: AsyncClient, auth_headers: dict):
    response = await client.get("/api/v1/admin/products", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert data["total"] >= 1


@pytest.mark.asyncio
async def test_admin_product_list_skips_invalid_legacy_documents(
    client: AsyncClient, auth_headers: dict
):
    collection = Product.get_pymongo_collection()
    existing = await client.get("/api/v1/admin/products", headers=auth_headers)
    assert existing.status_code == 200
    expected_total = existing.json()["total"]

    invalid = await collection.insert_one(
        {"status": "draft", "display_order": -1}
    )
    try:
        response = await client.get("/api/v1/admin/products", headers=auth_headers)
    finally:
        await collection.delete_one({"_id": invalid.inserted_id})

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == expected_total
    assert len(data["items"]) > 0


@pytest.mark.asyncio
async def test_create_and_delete_product(client: AsyncClient, auth_headers: dict):
    # 1. Create Product
    product_payload = {
        "name": "Integration Test Product",
        "short_description": "Testing product creation flow",
        "detailed_description": "Comprehensive integration test details",
        "features": ["Feature A", "Feature B"],
        "benefits": ["Benefit 1"],
        "status": "published",
        "display_order": 99,
    }
    create_res = await client.post(
        "/api/v1/admin/products",
        json=product_payload,
        headers=auth_headers,
    )
    assert create_res.status_code == 201
    created_data = create_res.json()
    product_id = created_data["id"]
    slug = created_data["slug"]
    assert slug == "integration-test-product"

    # 2. Get Public Product by Slug
    public_res = await client.get(f"/api/v1/public/products/{slug}")
    assert public_res.status_code == 200
    assert public_res.json()["name"] == "Integration Test Product"

    # 3. Update Product
    update_res = await client.put(
        f"/api/v1/admin/products/{product_id}",
        json={"short_description": "Updated short description"},
        headers=auth_headers,
    )
    assert update_res.status_code == 200
    assert update_res.json()["short_description"] == "Updated short description"

    # 4. Status to Draft
    status_res = await client.patch(
        f"/api/v1/admin/products/{product_id}/status",
        json={"status": "draft"},
        headers=auth_headers,
    )
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "draft"

    # 5. Check public list: draft must NOT be returned in public list
    public_list = await client.get("/api/v1/public/products")
    assert public_list.status_code == 200
    items = public_list.json()
    assert not any(p["id"] == product_id for p in items)

    # 6. Delete Product
    del_res = await client.delete(f"/api/v1/admin/products/{product_id}", headers=auth_headers)
    assert del_res.status_code == 200


@pytest.mark.asyncio
async def test_unauthorized_product_creation(client: AsyncClient):
    response = await client.post(
        "/api/v1/admin/products",
        json={"name": "Hacker Product", "short_description": "Should fail"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_product_pricing_create_update_and_public_serialization(
    client: AsyncClient, auth_headers: dict
):
    # Create with pricing
    create_res = await client.post(
        "/api/v1/admin/products",
        json={
            "name": "Priced Enterprise Suite",
            "short_description": "Suite with pricing fields",
            "status": "published",
            "todays_price": 4999.0,
            "regular_price": 7999.0,
            "offer_price": 3999.0,
            "currency": "INR",
        },
        headers=auth_headers,
    )
    assert create_res.status_code == 201
    created = create_res.json()
    product_id = created["id"]
    slug = created["slug"]
    assert created["todays_price"] == 4999.0
    assert created["regular_price"] == 7999.0
    assert created["offer_price"] == 3999.0
    assert created["currency"] == "INR"

    # Public product endpoint includes pricing
    pub_res = await client.get(f"/api/v1/public/products/{slug}")
    assert pub_res.status_code == 200
    assert pub_res.json()["offer_price"] == 3999.0

    # Homepage compat endpoint includes pricing in productModules
    compat_res = await client.get("/platform/api/v1/homepage-cmss")
    assert compat_res.status_code == 200
    modules = compat_res.json()["productModules"]
    matched = next((m for m in modules if m["id"] == product_id), None)
    assert matched is not None
    assert matched["todays_price"] == 4999.0
    assert matched["regular_price"] == 7999.0
    assert matched["offer_price"] == 3999.0
    assert matched["currency"] == "INR"

    # Update pricing
    update_res = await client.put(
        f"/api/v1/admin/products/{product_id}",
        json={"todays_price": 4499.0, "currency": "USD"},
        headers=auth_headers,
    )
    assert update_res.status_code == 200
    assert update_res.json()["todays_price"] == 4499.0
    assert update_res.json()["currency"] == "USD"

    # Reject negative pricing
    bad_res = await client.post(
        "/api/v1/admin/products",
        json={
            "name": "Negative Price Product",
            "short_description": "Should fail validation",
            "todays_price": -10,
        },
        headers=auth_headers,
    )
    assert bad_res.status_code == 422

    # Cleanup
    del_res = await client.delete(f"/api/v1/admin/products/{product_id}", headers=auth_headers)
    assert del_res.status_code == 200
