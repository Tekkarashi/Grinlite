from shop.export import export_invoice


def test_export_contains_total():
    assert "total" in export_invoice([(1, "1.00")])
