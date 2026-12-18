from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_index_page(client: Client) -> None:
    response = client.get("/")
    assert response.status_code == 200
